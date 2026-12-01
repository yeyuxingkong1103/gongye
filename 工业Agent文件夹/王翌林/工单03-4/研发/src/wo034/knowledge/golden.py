# -*- coding: utf-8 -*-
"""Golden Test Set 管理：新案例自动转样本，并用于知识更新后的回归测试。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import jsonl_append, jsonl_read, now_iso


class GoldenSet:
    """基线样本 + 增量样本（每个审核通过案例自动新增）。"""

    def __init__(self, baseline: Optional[Path] = None,
                 incremental: Optional[Path] = None) -> None:
        self.baseline_path = Path(baseline) if baseline else CONFIG.GOLDEN_KNOWLEDGE
        self.incremental_path = (Path(incremental) if incremental else
                                 CONFIG.KNOWLEDGE_DIR / "golden_incremental.jsonl")
        self.extra: List[Dict] = jsonl_read(self.incremental_path)

    def samples(self) -> List[Dict]:
        return jsonl_read(self.baseline_path) + list(self.extra)

    @staticmethod
    def query_of(case: Dict) -> str:
        return " ".join(str(case.get(k, "")) for k in
                        ("device_id", "fault_code", "fault_type", "phenomenon",
                         "confirmed_root_cause"))

    def add_case(self, case: Dict) -> Dict:
        sample = {"sample_id": f"GS-{case['case_id']}",
                  "query": self.query_of(case),
                  "expected_case_id": case["case_id"],
                  "source": "workorder_ingest",
                  "workorder_id": case.get("workorder_id"),
                  "created_at": now_iso()}
        jsonl_append(self.incremental_path, [sample])
        self.extra.append(sample)
        return sample

    def snapshot(self) -> List[Dict]:
        return list(self.extra)

    def restore(self, snapshot: List[Dict]) -> None:
        from ..common.utils import jsonl_rewrite

        self.extra = list(snapshot)
        jsonl_rewrite(self.incremental_path, self.extra)

    def evaluate(self, vector_store, top_k: int = 3) -> Dict:
        details = []
        hits = top1 = 0
        samples = self.samples()
        for sample in samples:
            results = vector_store.search(sample["query"], top_k=top_k)
            ids = [r["case_id"] for r in results]
            hit = sample["expected_case_id"] in ids
            top = bool(ids) and ids[0] == sample["expected_case_id"]
            hits += int(hit)
            top1 += int(top)
            details.append({"sample_id": sample.get("sample_id"),
                            "expected": sample["expected_case_id"],
                            "top_ids": ids, "hit_at_3": hit, "hit_at_1": top})
        total = len(samples) or 1
        return {"samples": len(samples), "hit_at_3": round(hits / total, 4),
                "hit_at_1": round(top1 / total, 4),
                "threshold": CONFIG.KNOWLEDGE_REGRESSION_THRESHOLD,
                "passed": round(hits / total, 4) >= CONFIG.KNOWLEDGE_REGRESSION_THRESHOLD,
                "details": details}
