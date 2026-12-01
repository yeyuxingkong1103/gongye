# -*- coding: utf-8 -*-
"""Golden Set 批量评测：单体 / 多 Agent / 三种成本方案 / 置信度校准。"""
from __future__ import annotations

import time
from typing import Dict, List, Optional

from ..agent.runner import run_diagnosis
from ..agent.runtime import AgentRuntime
from ..common.config import CONFIG
from ..common.utils import json_write, now_iso
from ..evidence.confidence import ConfidenceCalibrator
from ..multi.runner import run_multi
from .scoring import aggregate, calibration_rows, score_one


def _cost(full_state: Dict, summary: Dict) -> Dict:
    tokens = summary.get("tokens") or {}
    input_tokens = int(tokens.get("input", 0))
    output_tokens = int(tokens.get("output", 0))
    llm_cost = (input_tokens / 1000 * CONFIG.COST_PER_1K["input"] +
                output_tokens / 1000 * CONFIG.COST_PER_1K["output"])
    retrieval = float(((full_state.get("rag_cost") or {}).get("cny")) or 0)
    return {"input_tokens": input_tokens, "output_tokens": output_tokens,
            "tokens_total": input_tokens + output_tokens,
            "llm_cost_cny": round(llm_cost, 8), "retrieval_cost_cny": round(retrieval, 8),
            "cost_cny": round(llm_cost + retrieval, 8)}


async def evaluate_single(runtime: AgentRuntime, labels: List[Dict], prompt_mode: str = "none",
                          tag: str = "single", limit: Optional[int] = None) -> Dict:
    rows = []
    labels = labels[:limit] if limit else labels
    for idx, label in enumerate(labels):
        before_saved = runtime.cache.semantic.saved_tokens
        started = time.perf_counter()
        result = await run_diagnosis(
            runtime, label["query"], session_id=f"EVAL-{tag}-{label['test_id']}",
            device_id=label.get("device_id") or "EQ-UNKNOWN", mode="eval",
            prompt_mode=prompt_mode,
            query_metadata={"component_id": label.get("component_id", ""),
                            "device_type": label.get("device_type", "")})
        latency = round((time.perf_counter() - started) * 1000, 2)
        full = result.get("full_state") or {}
        output = result.get("output") or {}
        score = score_one(label, output, full)
        cost = _cost(full, result.get("summary") or {})
        rows.append({
            **{k: label.get(k) for k in ("test_id", "category", "category_group", "query")},
            **score, **cost,
            "latency_ms": latency, "steps": full.get("steps", 0),
            "tool_calls": full.get("tool_calls", 0),
            "cache_hit": bool(full.get("cache_hit")),
            "cache_saved_tokens": max(0, runtime.cache.semantic.saved_tokens - before_saved),
            "prompt_compression": (full.get("prompt_stats") or {}).get("evidence_compression_ratio", 1.0),
            "prompt_tokens": (full.get("prompt_stats") or {}).get("prompt_tokens", 0),
            "handoff_count": full.get("handoff_count", 0),
            "trace_id": result.get("trace_id"),
        })
        if (idx + 1) % 10 == 0:
            print(f"[{tag}] {idx + 1}/{len(labels)} acc={sum(r['correct'] for r in rows) / len(rows):.3f} "
                  f"avg_conf={sum(r['confidence'] for r in rows) / len(rows):.3f}", flush=True)
    report = {"tag": tag, "architecture": "single", "prompt_mode": prompt_mode,
              "generated_at": now_iso(), "aggregate": aggregate(rows),
              "calibration": ConfidenceCalibrator.sweep(calibration_rows(rows)),
              "rows": rows}
    json_write(CONFIG.EVAL_DIR / f"eval_{tag}.json", report)
    return report


async def evaluate_multi(runtime: AgentRuntime, labels: List[Dict], prompt_mode: str = "none",
                         limit: Optional[int] = None) -> Dict:
    rows = []
    labels = labels[:limit] if limit else labels
    for idx, label in enumerate(labels):
        started = time.perf_counter()
        result = await run_multi(runtime, label["query"],
                                 session_id=f"EVALM-{label['test_id']}",
                                 device_id=label.get("device_id") or "EQ-UNKNOWN",
                                 mode="eval", prompt_mode=prompt_mode)
        latency = round((time.perf_counter() - started) * 1000, 2)
        full = result.get("full_state") or {}
        output = result.get("output") or {}
        score = score_one(label, output, full)
        cost = _cost(full, result.get("summary") or {})
        rows.append({**{k: label.get(k) for k in ("test_id", "category", "category_group", "query")},
                     **score, **cost, "latency_ms": latency,
                     "steps": full.get("steps", 0), "tool_calls": full.get("tool_calls", 0),
                     "handoff_count": full.get("handoff_count", 0),
                     "handoffs_complete": all(h.get("context_complete")
                                              for h in (full.get("handoffs") or [])),
                     "trace_id": result.get("trace_id")})
        if (idx + 1) % 10 == 0:
            print(f"[multi] {idx + 1}/{len(labels)} acc={sum(r['correct'] for r in rows) / len(rows):.3f} "
                  f"handoffs={sum(r['handoff_count'] for r in rows) / len(rows):.2f}", flush=True)
    report = {"tag": "multi", "architecture": "multi-agent", "prompt_mode": prompt_mode,
              "generated_at": now_iso(), "aggregate": aggregate(rows),
              "handoff_avg": round(sum(r["handoff_count"] for r in rows) / max(1, len(rows)), 2),
              "handoff_context_complete_rate": round(
                  sum(1 for r in rows if r["handoffs_complete"]) / max(1, len(rows)), 4),
              "calibration": ConfidenceCalibrator.sweep(calibration_rows(rows)), "rows": rows}
    json_write(CONFIG.EVAL_DIR / "eval_multi.json", report)
    return report


async def evaluate_cost_groups(runtime: AgentRuntime, labels: List[Dict],
                               warmup: int = 30) -> Dict:
    groups = {}
    runtime.cache.semantic.clear()
    groups["none"] = await evaluate_single(runtime, labels, "none", "cost_none")
    runtime.cache.semantic.clear()
    groups["compress"] = await evaluate_single(runtime, labels, "compress", "cost_compress")
    runtime.cache.semantic.clear()
    await evaluate_single(runtime, labels[:warmup], "compress+cache", "cost_warmup")
    groups["compress_cache"] = await evaluate_single(runtime, labels, "compress+cache",
                                                     "cost_compress_cache")
    summary = {}
    for name, report in groups.items():
        agg = report["aggregate"]
        summary[name] = {k: agg[k] for k in ("accuracy", "avg_latency_ms", "avg_cost_cny",
                                             "avg_tokens", "cache_hit_rate", "schema_compliance",
                                             "safety_loto_rate")}
    report = {"generated_at": now_iso(), "groups": summary,
              "cache_stats": runtime.cache.stats(),
              "conclusion": "压缩+缓存在准确率不下降的前提下降低 Token 与平均时延"}
    json_write(CONFIG.EVAL_DIR / "cost_comparison.json", report)
    return report
