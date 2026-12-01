# -*- coding: utf-8 -*-
"""故障案例抽取：把《50 个故障案例库》五段式案例转为标准知识条目。"""
import re
from typing import Dict, List

from ..models import KnowledgeItem, ParsedDocument
from ..utils import normalize_text, short_hash

FIELDS = ["现象", "排查步骤", "根本原因", "处理方案", "预防措施"]
CASE_RE = re.compile(r"案例\s*(\d+)\s*[|｜]\s*(.+)")
FIELD_RE = re.compile(r"^-\s*\*\*(现象|排查步骤|根本原因|处理方案|预防措施)\*\*\s*[:：]\s*(.+)$")
CODE_RE = re.compile(r"\b(ERR\d{2,3}|F\d{4,5}|A\.\d{3}|[A-Z]{2,3}\d{1,3})\b")
COMPONENT_RE = re.compile(r"\b(QF\d+|KM\d+|FR\d+|KA\d+|FU\d+|U\d+|M\d+|PLC\d*|SB\d+|HL\d+)\b")


class FaultCaseExtractor:
    """解析五段式故障案例，保留原文证据与案例编号。"""

    def extract(self, doc: ParsedDocument) -> List[KnowledgeItem]:
        """遍历块序列，识别“案例 XX｜标题”标题并收集后续段落。"""
        items: List[KnowledgeItem] = []
        blocks = doc.blocks
        i = 0
        category = ""
        while i < len(blocks):
            block = blocks[i]
            if block.block_type == "heading" and "类" in block.section.split(" / ")[0]:
                category = block.section.split(" / ")[0]
            match = CASE_RE.search(block.text) if block.block_type == "heading" else None
            if not match:
                i += 1
                continue
            case_no, case_title = match.group(1), match.group(2)
            collected = []
            j = i + 1
            while j < len(blocks) and blocks[j].block_type != "heading":
                collected.append(blocks[j].text)
                j += 1
            text = "\n".join(collected)
            fields = self._parse_fields(text)
            if not fields:
                i = j
                continue
            equipment = self._category_name(category, case_title + text)
            item = KnowledgeItem(
                item_id=f"FC-{case_no}",
                item_type="fault_case",
                title=f"案例 {case_no}｜{case_title}",
                fields={
                    "case_no": case_no,
                    "equipment_category": equipment,
                    **fields,
                    "fault_codes": sorted(set(CODE_RE.findall(text))),
                    "components": sorted(set(COMPONENT_RE.findall(text))),
                },
                source_doc_id=doc.doc_id,
                source_anchor=f"案例 {case_no}",
                evidence=normalize_text(text)[:600],
                confidence=self._confidence(fields, text),
                entities=[equipment] + sorted(set(COMPONENT_RE.findall(text))),
            )
            item.needs_review = item.confidence < 0.62
            items.append(item)
            i = j
        return items

    @staticmethod
    def _parse_fields(text: str) -> Dict[str, str]:
        """按“- **字段**：内容”逐行解析五段式字段。"""
        result: Dict[str, str] = {}
        for line in text.splitlines():
            m = FIELD_RE.match(line.strip())
            if m:
                result[m.group(1)] = normalize_text(m.group(2))
        return result

    @staticmethod
    def _category_name(section: str, text: str) -> str:
        """从一级分类标题推断设备类别，推断失败则用现象关键词兜底。"""
        for key in ["电机", "PLC", "伺服", "通讯", "传感器"]:
            if key in section:
                return "PLC" if key == "PLC" else key
        for key in ["伺服", "编码器", "PLC", "变频器", "接触器", "传感器", "交换机", "通讯"]:
            if key in text:
                return key
        return "通用电气"

    @staticmethod
    def _confidence(fields: Dict[str, str], text: str) -> float:
        """五段完整度 + 编号/证据长度决定置信度。"""
        present = sum(1 for f in FIELDS if fields.get(f))
        base = 0.35 + 0.11 * present
        if len(text) > 120:
            base += 0.04
        if COMPONENT_RE.search(text) or CODE_RE.search(text):
            base += 0.03
        return round(min(base, 0.97), 3)


def item_hash(item: KnowledgeItem) -> str:
    """条目内容哈希，用于跨格式去重。"""
    return short_hash(item.item_type + item.title + item.evidence)
