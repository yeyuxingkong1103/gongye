# -*- coding: utf-8 -*-
"""Golden Test Set 构建：从知识条目自动生成 120+ 条“问题—答案—证据”评测集。"""
import re
from typing import Dict, List

from ..models import KnowledgeItem
from .query_bank import CHECK_QUERIES, FAULT_QUERIES, POLICY_QUERIES, SPARE_QUERIES


class GoldenSetBuilder:
    """按题型模板生成评测问题，优先使用人工口语 Query 库。"""

    def build(self, items: List[KnowledgeItem], drawings: List[Dict]) -> List[Dict]:
        """生成评测集，覆盖故障、点检、备件、制度、设备、应急与图纸七类。"""
        cases = [i for i in items if i.item_type == "fault_case"]
        checks = [i for i in items if i.item_type == "check_rule"]
        spares = [i for i in items if i.item_type == "spare_part"]
        policies = [i for i in items if i.item_type == "policy" and i.item_id.startswith("RL-")]
        devices = [i for i in items if i.item_type == "device"]
        emergencies = [i for i in items if i.item_type == "emergency"]

        rows: List[Dict] = []
        rows += [self._fault_q(i) for i in cases]
        rows += [self._check_q(i) for i in checks[:20]]
        rows += [self._spare_q(i) for i in spares]
        rows += [self._policy_q(i) for i in policies[:10]]
        rows += [self._device_q(i) for i in devices[:6]]
        rows += [self._emergency_q(i) for i in emergencies[:6]]
        rows += [self._drawing_q(d) for d in drawings[:10]]
        for idx, row in enumerate(rows, start=1):
            row["qid"] = f"Q{idx:03d}"
        return rows

    @staticmethod
    def _base(item: KnowledgeItem, qtype: str, question: str, keywords: List[str]) -> Dict:
        return {
            "question": question, "qtype": qtype,
            "gold_doc": item.source_doc_id, "gold_anchor": item.source_anchor,
            "gold_item_id": item.item_id, "gold_keywords": keywords,
        }

    def _fault_q(self, item: KnowledgeItem) -> Dict:
        """优先用口语 Query 库；缺失时用“现象”自动生成兜底。"""
        case_no = str(item.fields.get("case_no", "")).zfill(2)
        question = FAULT_QUERIES.get(case_no)
        if not question:
            phenomenon = (item.fields.get("现象") or item.title).split("。")[0][:48]
            question = f"{phenomenon}，可能是什么原因？应该怎么处理？"
        return self._base(item, "fault_case", question,
                          [item.source_anchor, item.fields.get("根本原因", "")[:12]])

    def _check_q(self, item: KnowledgeItem) -> Dict:
        key = f"{item.fields.get('device_class')}｜{item.fields.get('item')}"
        question = CHECK_QUERIES.get(key) or \
            f"{item.fields.get('device_class')}的“{item.fields.get('item')}”正常范围是多少？"
        return self._base(item, "check_rule", question,
                          [item.fields.get("item", ""), item.fields.get("normal_range", "")[:10]])

    def _spare_q(self, item: KnowledgeItem) -> Dict:
        seq = str(item.fields.get("seq", ""))
        question = SPARE_QUERIES.get(seq) or \
            f"{item.title}的型号和安全库存线分别是多少？现在库存够吗？"
        return self._base(item, "spare_part", question, [item.title])

    def _policy_q(self, item: KnowledgeItem) -> Dict:
        no = str(item.fields.get("rule_no"))
        question = POLICY_QUERIES.get(no) or f"电气安全红线第 {no} 条的内容是什么？"
        rule = str(item.fields.get("rule") or "")
        return self._base(item, "policy", question, [rule[:14] or f"红线第 {no} 条"])

    def _device_q(self, item: KnowledgeItem) -> Dict:
        code = item.fields.get("device_code")
        return self._base(item, "device", f"设备编号 {code} 对应哪台设备？型号和安装地点是什么？",
                          [code, item.title])

    def _emergency_q(self, item: KnowledgeItem) -> Dict:
        return self._base(item, "emergency", f"{item.title}应该怎么处置？", [item.title[:12]])

    @staticmethod
    def _drawing_q(drawing: Dict) -> Dict:
        comps = [c["code"] for c in drawing.get("components", [])[:2]]
        code = comps[0] if comps else "QF1"
        return {
            "question": f"图纸《{drawing['title']}》中 {code} 与哪些元件相连？",
            "qtype": "drawing", "gold_doc": drawing["doc_id"],
            "gold_anchor": drawing["title"], "gold_item_id": drawing["drawing_id"],
            "gold_keywords": [code, drawing["title"]],
        }
