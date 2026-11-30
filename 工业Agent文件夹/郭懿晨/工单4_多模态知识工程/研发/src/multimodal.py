"""工单4（03-1）—— 电气图纸与复杂表格多模态识别。

模拟 Qwen-VL/OCR 对电气原理图的识别：提取 QF/KM/FR/U1/PLC 等元器件编号、
名称、功能与连接关系，输出结构化 JSON，并为图纸生成可检索摘要；识别
置信度不足的图纸标记人工复核。同时提供跨页表格的表头重建。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict, field
from typing import Dict, List

# 元器件编号模式：QF1 / KM2 / FR3 / U1 / PLC
COMPONENT_PATTERN = re.compile(r"\b(QF\d+|KM\d+|FR\d+|U\d+|PLC\d*|FU\d+|QF|KM|FR)\b")
# 元器件类型 -> 功能
TYPE_FUNCTION = {
    "QF": "断路器（过载/短路保护）", "KM": "交流接触器（主回路通断）",
    "FR": "热继电器（过载保护）", "U": "变频器/驱动器", "PLC": "可编程控制器",
    "FU": "熔断器（短路保护）",
}


@dataclass
class Component:
    """图纸元器件。"""
    comp_id: str
    comp_type: str
    function: str
    upstream: List[str] = field(default_factory=list)
    downstream: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DiagramResult:
    """单张图纸识别结果。"""
    diagram_id: str
    components: List[Component]
    connections: List[Dict[str, str]]
    summary: str
    confidence: float
    needs_review: bool

    def to_dict(self) -> dict:
        data = asdict(self)
        return data


class DiagramRecognizer:
    """电气原理图结构化识别（模拟多模态大模型）。"""

    def __init__(self, review_threshold: float = 0.7) -> None:
        self.review_threshold = review_threshold

    @staticmethod
    def _type_of(comp_id: str) -> str:
        """从编号推断类型（字母前缀）。"""
        m = re.match(r"([A-Z]+)", comp_id)
        return m.group(1) if m else "UNKNOWN"

    def recognize(self, diagram_id: str, ocr_text: str) -> DiagramResult:
        """识别图纸中的元器件、功能与上下游关系。"""
        ids = []
        for cid in COMPONENT_PATTERN.findall(ocr_text):
            full = re.match(r"(QF|KM|FR|FU|U|PLC)\d*", cid)
            cid = full.group(0) if full else cid
            if cid not in ids:
                ids.append(cid)
        comps = []
        for i, cid in enumerate(ids):
            ctype = self._type_of(cid)
            comps.append(Component(
                comp_id=cid, comp_type=ctype,
                function=TYPE_FUNCTION.get(ctype, "未知器件"),
                upstream=[ids[i - 1]] if i > 0 else [],
                downstream=[ids[i + 1]] if i < len(ids) - 1 else [],
            ))
        connections = []
        for i in range(len(ids) - 1):
            connections.append({"from": ids[i], "to": ids[i + 1], "type": "主回路串联"})
        # 置信度：识别到元器件且编号规范则高
        confidence = round(min(0.95, 0.5 + 0.1 * len(comps)), 2) if comps else 0.2
        summary = ("本图纸包含元器件：" +
                   "；".join(f"{c.comp_id}({c.function})" for c in comps) +
                   f"。控制回路主链：{' → '.join(ids)}。")
        return DiagramResult(
            diagram_id=diagram_id, components=comps, connections=connections,
            summary=summary, confidence=confidence,
            needs_review=confidence < self.review_threshold,
        )


class TableReconstructor:
    """跨页/复杂表格重建：保留表头并映射参数行。"""

    def reconstruct(self, tables: List[Dict]) -> List[Dict]:
        """把解析器产出的表格块重建为「表头字段 -> 值」记录。"""
        records = []
        for table in tables:
            header = table.get("header", [])
            for row in table.get("rows", []):
                if not row:
                    continue
                # 表头与数据列数不一致时按最短对齐，避免错位
                pairs = dict(zip(header, row))
                pairs["_section"] = table.get("section", "")
                records.append(pairs)
        return records

    @staticmethod
    def validate_header_preserved(records: List[Dict]) -> Dict:
        """校验记录是否保留了表头字段（防止丢表头）。"""
        if not records:
            return {"total": 0, "with_header": 0, "ok": False}
        with_header = sum(1 for r in records if any(k not in ("_section",) for k in r))
        return {"total": len(records), "with_header": with_header,
                "ok": with_header == len(records)}


if __name__ == "__main__":
    rec = DiagramRecognizer().recognize("DWG-INV-01", "QF1 进线 KM1 接触器 FR1 热继 U1 变频器 PLC 控制")
    print("识别置信度:", rec.confidence, "需复核:", rec.needs_review)
    print("摘要:", rec.summary)
