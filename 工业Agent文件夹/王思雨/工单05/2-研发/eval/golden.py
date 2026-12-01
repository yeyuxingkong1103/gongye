"""Golden 测试集加载与一致性校验（工单02）。"""
from __future__ import annotations

import json
from pathlib import Path

from industrial_diag.config import settings


def load_golden(path: Path | None = None) -> list[dict]:
    p = path or (settings.golden_dir / "golden_test_set.jsonl")
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def validate_golden(rows: list[dict]) -> dict:
    """Schema 校验：字段齐全、test_id 唯一连续、分布达标。"""
    errors = []
    ids = []
    cats = {"exact_code": 0, "multi_param": 0, "high_risk": 0}
    for r in rows:
        for k in ["test_id", "category", "query", "query_metadata", "ground_truth"]:
            if k not in r:
                errors.append(f"{r.get('test_id')}: missing {k}")
        qm = r.get("query_metadata", {})
        for k in ["device_type", "fault_code", "component_id"]:
            if k not in qm:
                errors.append(f"{r.get('test_id')}: missing query_metadata.{k}")
        gt = r.get("ground_truth", {})
        for k in ["expected_doc", "expected_section", "key_entities", "required_safety_step", "expected_spare_part_no"]:
            if k not in gt:
                errors.append(f"{r.get('test_id')}: missing ground_truth.{k}")
        if r.get("category") in cats:
            cats[r["category"]] += 1
        if r.get("category") == "high_risk" and not gt.get("required_safety_step"):
            errors.append(f"{r.get('test_id')}: high_risk missing required_safety_step")
        ids.append(r.get("test_id"))
    dup = len(ids) - len(set(ids))
    n = len(rows)
    dist = {k: round(v / n, 3) for k, v in cats.items()} if n else {}
    return {
        "total": n, "duplicates": dup, "errors": errors[:20], "error_count": len(errors),
        "category_counts": cats, "category_distribution": dist,
        "meets_min_100": n >= 100,
        "distribution_ok": (0.35 <= dist.get("exact_code", 0) <= 0.45 and
                            0.25 <= dist.get("multi_param", 0) <= 0.35 and
                            0.25 <= dist.get("high_risk", 0) <= 0.35),
    }
