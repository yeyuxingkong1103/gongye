# -*- coding: utf-8 -*-
"""任务2：电气原理图元器件识别与结构化。

生产环境由 Qwen-VL / MinerU 视觉模型识别图纸符号；本离线环境提供
**可插拔识别器**：默认 `SvgSymbolRecognizer` 读取矢量图纸的文字层与图元属性，
输出与视觉模型一致的 JSON 结构（元器件、类型、连接、置信度、复核标记）。
替换为视觉模型时只需实现同一个 `BaseDrawingRecognizer.recognize()` 接口。
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from ..common.storage import json_write

PREFIX_MAP = {
    "QS": "隔离开关", "QF": "断路器", "FU": "熔断器", "KM": "接触器", "FR": "热继电器",
    "U": "变频器", "M": "电机", "R": "制动电阻", "TC": "控制变压器", "PS": "开关电源",
    "PLC": "PLC", "HMI": "触摸屏", "SB": "按钮", "SA": "转换开关", "KA": "中间继电器",
    "KT": "时间继电器", "HL": "指示灯", "SQ": "限位开关", "B": "编码器",
    "PT": "温度传感器", "CT": "电流互感器", "X": "端子排", "YV": "电磁阀", "PE": "接地",
}


@dataclass
class Component:
    tag: str
    type: str
    name: str = ""
    confidence: float = 0.0
    needs_review: bool = False
    source_evidence: str = ""
    upstream: List[str] = field(default_factory=list)
    downstream: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "tag": self.tag, "type": self.type, "name": self.name,
            "confidence": round(self.confidence, 3), "needs_review": self.needs_review,
            "upstream": self.upstream, "downstream": self.downstream,
            "source_evidence": self.source_evidence,
        }


class BaseDrawingRecognizer:
    def recognize(self, svg_path: Path) -> Dict:
        raise NotImplementedError


class SvgSymbolRecognizer(BaseDrawingRecognizer):
    """规则/文字层识别器：按图元属性与位号前缀判定元器件类型。"""

    @staticmethod
    def _infer_type(tag: str) -> str:
        letters = "".join(ch for ch in tag if ch.isalpha()).upper()
        for prefix in sorted(PREFIX_MAP, key=len, reverse=True):
            if letters.startswith(prefix):
                return PREFIX_MAP[prefix]
        return "UNKNOWN"

    def recognize(self, svg_path: Path) -> Dict:
        tree = ET.parse(svg_path)
        root = tree.getroot()
        comps: List[Component] = []
        for elem in root.iter():
            if not elem.tag.endswith("g"):
                continue
            if "component" not in (elem.attrib.get("class") or ""):
                continue
            tag = elem.attrib.get("data-tag", "").strip()
            if not tag:
                continue
            declared = (elem.attrib.get("data-type") or "").strip()
            ctype = declared or self._infer_type(tag)
            conf = 0.99 if declared else (0.86 if ctype != "UNKNOWN" else 0.25)
            comp = Component(
                tag=tag, type=ctype, name=elem.attrib.get("data-name", ""),
                confidence=conf, needs_review=(ctype == "UNKNOWN" or conf < 0.6),
                source_evidence=f"{svg_path.name}#{tag}",
                upstream=[x for x in elem.attrib.get("data-from", "").split(",") if x],
                downstream=[x for x in elem.attrib.get("data-to", "").split(",") if x],
            )
            comps.append(comp)
        connections = []
        for c in comps:
            for up in c.upstream:
                connections.append({"from": up, "to": c.tag, "evidence": c.source_evidence})
        summary = self._summary(svg_path.name, comps)
        return {
            "drawing": svg_path.name,
            "component_count": len(comps),
            "components": [c.to_dict() for c in comps],
            "connections": connections,
            "review_queue": [c.tag for c in comps if c.needs_review],
            "summary": summary,
            "recognizer": "svg-symbol-rule-v1（生产可替换为 Qwen-VL）",
        }

    @staticmethod
    def _summary(name: str, comps: List[Component]) -> str:
        by_type: Dict[str, List[str]] = {}
        for c in comps:
            by_type.setdefault(c.type, []).append(c.tag)
        lines = [f"电气图纸 {name} 共识别 {len(comps)} 个元器件。"]
        for t, tags in by_type.items():
            lines.append(f"{t}：{', '.join(tags)}。")
        return " ".join(lines)


class DrawingEvaluator:
    """对照人工标注计算元器件识别准确率。"""

    def __init__(self, gt_path: Path) -> None:
        self.gt = json.loads(Path(gt_path).read_text(encoding="utf-8"))

    def evaluate(self, result: Dict) -> Dict:
        pred = {c["tag"]: c for c in result["components"]}
        total = len(self.gt["components"])
        correct, details = 0, []
        for g in self.gt["components"]:
            p = pred.get(g["tag"])
            ok = bool(p and p["type"] == g["type"])
            correct += int(ok)
            details.append({"tag": g["tag"], "expected": g["type"],
                            "predicted": p["type"] if p else None, "correct": ok})
        acc = correct / total if total else 0.0
        return {"total": total, "correct": correct, "accuracy": round(acc, 4),
                "target": 0.95, "passed": acc >= 0.95, "details": details}


def run_drawing_recognition(svg_path: Path, gt_path: Path, out_path: Path) -> Dict:
    result = SvgSymbolRecognizer().recognize(svg_path)
    result["evaluation"] = DrawingEvaluator(gt_path).evaluate(result)
    json_write(out_path, result)
    return result
