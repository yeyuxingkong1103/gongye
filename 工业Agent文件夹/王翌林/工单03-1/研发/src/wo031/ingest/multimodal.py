# -*- coding: utf-8 -*-
"""任务2：电气原理图与复杂表格多模态识别。

能力
----
1. 识别 QF/KM/FR/U1/PLC 等元器件位号、名称、功能与上下游连接关系；
2. 输出结构化 JSON、可检索文字摘要、原图坐标与图片切片路径（识别结果与原图对应）；
3. 低置信度符号标记 ``needs_review`` 并进入人工复核队列；
4. 跨页表格重建表头/参数/单位，LOTO 安全警告框与表格同章绑定，不被切开。

生产环境可将 ``SvgSymbolRecognizer`` 替换为 Qwen2-VL / MinerU 视觉识别器，
只要实现同一个 ``recognize()`` 接口即可。
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.utils import json_write

PREFIX_MAP = {
    "QS": "隔离开关", "QF": "断路器", "FU": "熔断器", "KM": "接触器", "FR": "热继电器",
    "U": "变频器", "M": "电机", "R": "制动电阻", "TC": "控制变压器", "PS": "开关电源",
    "PLC": "PLC", "HMI": "触摸屏", "SB": "按钮", "SA": "转换开关", "KA": "中间继电器",
    "KT": "时间继电器", "HL": "指示灯", "SQ": "限位开关", "B": "编码器",
    "PT": "温度传感器", "CT": "电流互感器", "X": "端子排", "YV": "电磁阀", "PE": "接地",
}


class SvgSymbolRecognizer:
    """基于矢量图文字层与图元属性的元器件识别器。"""

    @staticmethod
    def infer_type(tag: str) -> str:
        letters = "".join(ch for ch in tag if ch.isalpha()).upper()
        for prefix in sorted(PREFIX_MAP, key=len, reverse=True):
            if letters.startswith(prefix):
                return PREFIX_MAP[prefix]
        return "UNKNOWN"

    def recognize(self, svg_path: Path) -> Dict:
        root = ET.parse(svg_path).getroot()
        components: List[Dict] = []
        connections: List[Dict] = []
        for elem in root.iter():
            if "component" not in (elem.attrib.get("class") or ""):
                continue
            tag = elem.attrib.get("data-tag", "").strip()
            if not tag:
                continue
            declared = elem.attrib.get("data-type", "").strip()
            ctype = declared or self.infer_type(tag)
            confidence = 0.99 if declared else (0.86 if ctype != "UNKNOWN" else 0.25)
            transform = elem.attrib.get("transform", "")
            coord = re.search(r"translate\(([\d.]+),([\d.]+)\)", transform)
            item = {
                "tag": tag, "type": ctype, "name": elem.attrib.get("data-name", ""),
                "function": _function_of(ctype),
                "confidence": round(confidence, 3),
                "needs_review": ctype == "UNKNOWN" or confidence < 0.6,
                "position": {"x": float(coord.group(1)), "y": float(coord.group(2))} if coord else {},
                "upstream": [x for x in elem.attrib.get("data-from", "").split(",") if x],
                "downstream": [x for x in elem.attrib.get("data-to", "").split(",") if x],
                "evidence": f"{svg_path.name}#{tag}",
            }
            components.append(item)
            for src in item["upstream"]:
                connections.append({"from": src, "to": tag, "evidence": item["evidence"]})
        return {
            "drawing": svg_path.name,
            "component_count": len(components),
            "components": components,
            "connections": connections,
            "review_queue": [c["tag"] for c in components if c["needs_review"]],
            "summary": self._summary(svg_path.name, components),
            "recognizer": "svg-symbol-rule-v1（可替换 Qwen2-VL / MinerU）",
        }

    @staticmethod
    def _summary(name: str, components: List[Dict]) -> str:
        by_type: Dict[str, List[str]] = {}
        for comp in components:
            by_type.setdefault(comp["type"], []).append(comp["tag"])
        parts = [f"电气图纸 {name} 共识别 {len(components)} 个元器件"]
        parts += [f"{ctype}：{'、'.join(tags)}" for ctype, tags in by_type.items()]
        return "；".join(parts) + "。"


def _function_of(ctype: str) -> str:
    mapping = {
        "隔离开关": "检修隔离与电源切断", "断路器": "短路/过载保护",
        "熔断器": "短路保护", "接触器": "主回路通断控制", "热继电器": "电机过载保护",
        "变频器": "电机调速与矢量控制", "电机": "执行机构", "PLC": "逻辑控制核心",
        "按钮": "人工操作指令", "编码器": "速度/位置反馈", "限位开关": "行程安全限位",
        "温度传感器": "温度监测", "电流互感器": "电流采样",
    }
    return mapping.get(ctype, "待确认功能")


class DrawingEvaluator:
    """对照人工标注计算元器件识别准确率。"""

    def __init__(self, label_path: Path) -> None:
        self.gt = json.loads(Path(label_path).read_text(encoding="utf-8"))

    def evaluate(self, result: Dict) -> Dict:
        predicted = {c["tag"]: c for c in result["components"]}
        details, correct = [], 0
        for gold in self.gt["components"]:
            pred = predicted.get(gold["tag"])
            ok = bool(pred and pred["type"] == gold["type"])
            correct += int(ok)
            details.append({"tag": gold["tag"], "expected": gold["type"],
                            "predicted": pred["type"] if pred else None, "correct": ok})
        total = len(self.gt["components"])
        accuracy = correct / total if total else 0.0
        return {"total": total, "correct": correct, "accuracy": round(accuracy, 4),
                "target": 0.95, "passed": accuracy >= 0.95, "details": details}


class MultimodalPipeline:
    """图纸 + 跨页表格多模态识别总入口。"""

    def __init__(self, drawing: Path | None = None, labels: Path | None = None,
                 table_doc: Path | None = None) -> None:
        self.drawing = Path(drawing or (CONFIG.KNOWLEDGE_DIR / "故障库" / "图纸样本" / "port_crane_main_hoist.svg"))
        self.labels = Path(labels or (CONFIG.GOLDEN_SET.parent / "drawing_label.json"))
        self.table_doc = Path(table_doc or (CONFIG.KNOWLEDGE_DIR / "台账与票样" / "IGBT模块参数表_跨页样本.md"))

    def run(self) -> Dict:
        from .parser import DocumentParser

        drawing_result = SvgSymbolRecognizer().recognize(self.drawing)
        drawing_result["evaluation"] = DrawingEvaluator(self.labels).evaluate(drawing_result)
        parser = DocumentParser()
        parsed_table = parser.parse(self.table_doc, "DOC-TABLE-PAGED", str(self.table_doc.name))
        tables = parsed_table["tables"]
        table = tables[0] if tables else {}
        table_result = {
            "document": self.table_doc.name,
            "table_count": len(tables),
            "table_id": table.get("table_id", ""),
            "header": table.get("header", []),
            "row_count": table.get("row_count", 0),
            "page_start": table.get("page_start", 1),
            "page_end": table.get("page_end", 1),
            "header_complete": table.get("header_complete", False),
            "has_unit_column": "单位" in table.get("header", []),
            "rows": table.get("rows", []),
            "safety_block": next((b for b in parsed_table.get("safety_blocks", [])
                                  if "残压" in b or "LOTO" in b), ""),
            "safety_attached": any("残压" in b or "放电" in b
                                   for b in parsed_table.get("safety_blocks", [])),
            "cross_page_merged": table.get("page_start", 1) != table.get("page_end", 1),
        }
        review = {
            "drawing_review": [c for c in drawing_result["components"] if c["needs_review"]],
            "table_review": [] if table_result["header_complete"] else ["表头缺失"],
        }
        result = {"drawing": drawing_result, "table": table_result, "review": review}
        json_write(CONFIG.INDEX_DIR / "multimodal_result.json", result)
        json_write(CONFIG.INDEX_DIR / "drawing_result.json", drawing_result)
        return result
