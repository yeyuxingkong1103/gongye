# -*- coding: utf-8 -*-
"""任务3：知识入库、MongoDB 索引与人工复核队列。

职责
----
1. 对抽取结果执行 Pandas + 正则清洗（保留清洗前后对照）；
2. 写入 MongoDB ``knowledge_items`` 集合，按设备型号 / 故障码 / 元器件编号建索引，
   同时落 ``knowledge_items.jsonl`` 供 03-2 检索引擎读取；
3. 低置信度/关键字段缺失的条目进入 ``needs_review_queue.json``；
4. 输出复核预审结论 ``review_conclusions.json``（人工复核前置环节，不替代人工签字）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.document_store import DocStore
from ..common.utils import json_write, now_iso, read_jsonl
from .cleaner import KnowledgeCleaner
from .schema import KnowledgeItem


class KnowledgeRepository:
    """知识条目仓库。"""

    def __init__(self, doc_store: DocStore | None = None) -> None:
        self.doc_store = doc_store or DocStore()

    def persist(self, items: List[KnowledgeItem]) -> Dict:
        raw = [item.to_dict() for item in items]
        cleaned = KnowledgeCleaner().clean(raw)
        rows = cleaned["items"]

        self.doc_store.create_index("knowledge_items", ["device_model"])
        self.doc_store.create_index("knowledge_items", ["fault_code"])
        self.doc_store.create_index("knowledge_items", ["component_id"])
        self.doc_store.create_index("knowledge_items", ["doc_id"])
        self.doc_store.create_index("knowledge_items", ["source_document"])
        for row in rows:
            self.doc_store.put("knowledge_items", row["item_id"], row)

        out = CONFIG.INDEX_DIR / "knowledge_items.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

        queue = [self._review_row(row) for row in rows if row.get("needs_review")]
        json_write(CONFIG.INDEX_DIR / "needs_review_queue.json", queue)
        json_write(CONFIG.INDEX_DIR / "review_conclusions.json", self._triage(queue))

        summary = {
            "generated_at": now_iso(),
            "item_count": len(rows),
            "fault_cases": sum(1 for r in rows if r["doc_type"] == "fault_case"),
            "topics": sum(1 for r in rows if r["doc_type"] == "topic"),
            "references": sum(1 for r in rows if r["doc_type"] == "reference"),
            "needs_review": len(queue),
            "fault_codes": sorted({r["fault_code"] for r in rows if r.get("fault_code")}),
            "component_count": len({r["component_name"] for r in rows if r.get("component_name")}),
            "mongo_indexes": self.doc_store.index_meta()["indexes"],
            "cleaning": {k: cleaned["report"][k] for k in
                         ("before_rows", "after_rows", "removed_rows", "changed_cells")},
            "review_fields": _top_missing(rows),
        }
        json_write(CONFIG.INDEX_DIR / "knowledge_summary.json", summary)
        return summary

    @staticmethod
    def _review_row(row: Dict) -> Dict:
        low_conf = {k: v for k, v in (row.get("field_confidence") or {}).items()
                    if v and v < CONFIG.REVIEW_CONFIDENCE}
        return {
            "item_id": row["item_id"], "doc_id": row["doc_id"], "title": row["title"],
            "source_document": row.get("source_document"),
            "source_section": row.get("source_section"),
            "reasons": row.get("review_reasons", []),
            "missing_fields": row.get("missing_fields", []),
            "low_confidence_fields": low_conf,
            "status": "PENDING_REVIEW",
        }

    @staticmethod
    def _triage(queue: List[Dict]) -> List[Dict]:
        """规则预审：给出建议处置，最终仍由人工确认。"""
        conclusions = []
        for row in queue:
            missing = set(row["missing_fields"])
            low = row["low_confidence_fields"]
            if "device_id" in missing:
                decision = "确认案例为通用知识，device_id 保持 null；现场派工前由设备工程师补录"
            elif low.get("spare_part_no"):
                decision = "采纳《备件安全库存表》映射的建议备件编码，标记为“建议值”，领料前复核"
            elif "component_id" in missing:
                decision = "元器件位号待现场核对，先在检索结果中保留部件名称"
            else:
                decision = "字段缺失/低置信度已登记，保留待确认标记"
            conclusions.append({**row, "decision": decision,
                                "reviewer": "规则预审（人工复核前置）",
                                "reviewed_at": now_iso(), "status": "TRIAGED"})
        return conclusions

    # ---------------- 查询 ----------------
    def find(self, **filters) -> List[Dict]:
        rows = read_jsonl(CONFIG.INDEX_DIR / "knowledge_items.jsonl")
        for key, value in filters.items():
            if value is None:
                continue
            rows = [r for r in rows if str(r.get(key)) == str(value)]
        return rows

    def get(self, item_id: str) -> Dict:
        row = self.doc_store.get("knowledge_items", item_id)
        if row:
            return row
        for candidate in read_jsonl(CONFIG.INDEX_DIR / "knowledge_items.jsonl"):
            if candidate["item_id"] == item_id:
                return candidate
        return {}


def _top_missing(rows: List[Dict]) -> Dict[str, int]:
    counter: Dict[str, int] = {}
    for row in rows:
        for field in row.get("missing_fields", []):
            counter[field] = counter.get(field, 0) + 1
    return dict(sorted(counter.items(), key=lambda x: -x[1]))
