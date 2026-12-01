# -*- coding: utf-8 -*-
"""评测指标：Hit@K、分题型命中率、延迟分位数与 Token 成本。"""
import math
from typing import Dict, List


def percentile(values: List[float], p: float) -> float:
    """线性插值分位数（p 取 0~100）。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    pos = (len(ordered) - 1) * p / 100.0
    low, high = math.floor(pos), math.ceil(pos)
    if low == high:
        return round(ordered[low], 2)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (pos - low), 2)


def summarize(details: List[Dict], k: int = 3) -> Dict:
    """逐题明细 → 汇总指标。"""
    total = len(details)
    hits = sum(1 for row in details if row["hit"])
    by_type: Dict[str, List[int]] = {}
    for row in details:
        by_type.setdefault(row["qtype"], []).append(int(row["hit"]))
    return {
        "k": k, "total": total, "hits": hits,
        "hit_rate": round(hits / max(total, 1) * 100, 2),
        "by_type": {name: round(sum(vals) / len(vals) * 100, 2) for name, vals in by_type.items()},
        "by_type_count": {name: len(vals) for name, vals in by_type.items()},
    }


def latency_stats(values: List[float]) -> Dict:
    """平均 / P50 / P95 / 最大延迟（毫秒）。"""
    if not values:
        return {"avg": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "avg": round(sum(values) / len(values), 2),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "max": round(max(values), 2),
    }


def token_stats(baseline: List[int], enhanced: List[int]) -> Dict:
    """Token 成本对比：总量、均值与下降比例。"""
    base_avg = sum(baseline) / max(len(baseline), 1)
    enh_avg = sum(enhanced) / max(len(enhanced), 1)
    reduction = (base_avg - enh_avg) / base_avg * 100 if base_avg else 0.0
    return {
        "baseline_avg": round(base_avg, 1),
        "enhanced_avg": round(enh_avg, 1),
        "baseline_total": int(sum(baseline)),
        "enhanced_total": int(sum(enhanced)),
        "reduction_pct": round(reduction, 2),
    }
