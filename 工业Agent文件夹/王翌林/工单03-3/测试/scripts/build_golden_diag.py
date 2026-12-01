# -*- coding: utf-8 -*-
"""由 03-2 Golden Set 生成诊断评测标签（补充根因/安全/备件字段）。"""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
src = BASE / "测试" / "golden" / "golden_qa_v1.jsonl"
dst = BASE / "测试" / "golden" / "golden_diag_v1.jsonl"
rows = []
for line in src.read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    row = json.loads(line)
    gt = row.get("ground_truth", {})
    meta = row.get("query_metadata", {})
    label = {
        "test_id": row["test_id"],
        "category": row.get("category"),
        "category_group": row.get("category_group"),
        "query": row["query"],
        "device_id": "EQ-PORT-CRANE-03" if ("门机" in row["query"] or "ERR04" in row["query"].upper()) else "",
        "expected_doc": gt.get("expected_doc"),
        "expected_section": gt.get("expected_section"),
        "expected_fault_code": meta.get("fault_code") or "",
        "component_id": meta.get("component_id") or "",
        "device_type": meta.get("device_type") or "",
        "key_entities": gt.get("key_entities", []),
        "required_safety_step": gt.get("required_safety_step", ""),
        "expected_spare_part_no": gt.get("expected_spare_part_no") or "",
        "match_threshold": row.get("match_threshold", 2),
        "difficulty": "高" if row.get("category_group") == "高危停机及应急" else "中",
    }
    rows.append(label)

dst.parent.mkdir(parents=True, exist_ok=True)
dst.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
print("wrote", len(rows), dst)
print("spare", sum(1 for r in rows if r["expected_spare_part_no"]))
