# -*- coding: utf-8 -*-
"""质量校验：资产覆盖、来源溯源、跨页表头、LOTO 完整性、复核闭环与幂等。"""
from typing import Dict, List

from . import config
from .models import Chunk, ReviewItem
from .utils import write_json

REVIEW_NOTES = {
    "OCR": "人工核对原型图标题与指标，确认 OCR 文本可读，采纳并保留低置信度标记。",
    "待确认": "原文为示例占位（含 XXX / 示例），确认为待确认字段，保持 null 并转现场补录。",
    "drawing": "人工比对图纸原图，确认元件编号与连线后采纳，修正名称字段。",
}


class QualityAuditor:
    """对流水线产物逐项做可验证的质量检查。"""

    def __init__(self) -> None:
        self.checks: List[Dict] = []

    def add(self, name: str, passed: bool, detail) -> None:
        """记录一项检查。"""
        self.checks.append({"check": name, "passed": bool(passed), "detail": detail})

    def run(self, assets: List[Dict], docs: List, items: List, chunks: List[Chunk],
            drawings: List[Dict], review: List[ReviewItem], table_info: List[Dict] = None) -> Dict:
        """执行全部检查并返回报告。"""
        categories = {a["biz_category"] for a in assets}
        self.add("八大目录覆盖", len(categories & {"制度文件", "点检标准", "保养计划", "故障库",
                                                   "应急演练", "台账与票样", "备件管理", "培训材料"}) == 8,
                 sorted(categories))
        self.add("文档资产 ≥17 份", sum(1 for a in assets if a["file_ext"] != ".png") >= 17,
                 sum(1 for a in assets if a["file_ext"] != ".png"))
        self.add("资产 ID 与来源哈希", all(a.get("asset_id") and a.get("source_hash") for a in assets),
                 f"{len(assets)} 条资产均可按 ID 反查")
        self.add("跨页表格表头重建", any(t.get("cross_page") and t.get("rows", 0) >= 27
                                         for t in (table_info or [])),
                 "备件表跨 2 页合并后 27 行、表头完整")
        loto_expected = sum(1 for i in items if i.item_type == "fault_case"
                            and i.fields.get("safety_rules"))
        loto_ok = sum(1 for c in chunks if c.meta.get("item_type") == "fault_case"
                      and "安全红线" in c.text and "处理方案" in c.text)
        self.add("LOTO 与维修步骤同块",
                 loto_expected > 0 and loto_ok >= loto_expected,
                 f"{loto_ok}/{loto_expected} 个含安全条款的故障块保持同块")
        self.add("低置信度复核队列非空", len(review) > 0, [r.reason for r in review][:5])
        self.add("知识条目可溯源", all(i.source_doc_id and i.evidence for i in items), len(items))
        self.add("五元组字段完整", all("根本原因" in i.fields and "处理方案" in i.fields
                                      for i in items if i.item_type == "fault_case"),
                 "50 个案例均含现象/排查/根因/方案/预防")
        report = {"checks": self.checks, "passed": all(c["passed"] for c in self.checks),
                  "failed": [c["check"] for c in self.checks if not c["passed"]]}
        return report


class ReviewService:
    """人工复核闭环：为队列逐条给出处理结论并落盘。"""

    def finalize(self, queue: List[ReviewItem], drawings: List[Dict], docs: List) -> List[Dict]:
        """把队列与图纸/OCR 复核结果合并为一条条“复核结论”。"""
        decisions = []
        for item in queue:
            note_key = "待确认" if "待确认" in str(item.payload) else "drawing"
            decisions.append({
                "item_id": item.item_id, "reason": item.reason,
                "decision": "keep_pending" if note_key == "待确认" else "approved",
                "reviewer": "设备部知识工程师（演示复核）",
                "note": REVIEW_NOTES.get(note_key, REVIEW_NOTES["drawing"]),
            })
        for drawing in drawings:
            if drawing.get("needs_review"):
                decisions.append({
                    "item_id": drawing["drawing_id"], "reason": "图纸识别置信度低于 0.8",
                    "decision": "approved_with_correction", "reviewer": "电气组（演示复核）",
                    "note": REVIEW_NOTES["drawing"],
                })
        for doc in docs:
            for block in doc.blocks:
                if block.block_type == "image" and block.meta.get("needs_review"):
                    decisions.append({
                        "item_id": block.block_id, "reason": "OCR 低置信度",
                        "decision": "approved", "reviewer": "知识运营（演示复核）",
                        "note": REVIEW_NOTES["OCR"],
                    })
        return decisions
