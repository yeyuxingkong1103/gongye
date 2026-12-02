"""成本治理：Token 统计、Prompt 压缩（简单截断保留安全红线/故障码）、三组对比。

压缩为确定性规则实现（LLMLingua 本机不可用，降级项写入文档）。
成本为估算口径（元），非真实账单；批量评测不依赖在线 LLM。
"""
from __future__ import annotations

import re

from safety import ISOLATION_NOTICE, LOTO_STEPS, safety_system_prompt

PRICE_IN = 0.001 / 1000   # 元/输入token（估算口径，同 common.llm.estimate_cost）
PRICE_OUT = 0.002 / 1000


def count_tokens(text: str) -> int:
    """确定性估算：中文按字、英文/数字按词块。"""
    return len(re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]", text or ""))


def compress_prompt(full: str, *, max_chars: int = 600,
                    keep_codes: tuple[str, ...] = ("ERR04", "ERR02", "KM1", "QF2", "IGBT")) -> dict:
    """简单截断：保留安全红线、LOTO 五步、故障码、设备编号与单位，其余截断。"""
    system = safety_system_prompt()
    lines = [ln.strip() for ln in (full or "").splitlines() if ln.strip()]
    must = [ln for ln in lines if any(
        k.lower() in ln.lower() for k in (*LOTO_STEPS, *keep_codes, "EQ-", "℃", "V", "Hz", "A",
                                          "安全", "红线", "LOTO", "验电", "放电", "接地", "挂牌"))]
    rest = [ln for ln in lines if ln not in must]
    budget = max(0, max_chars - len(system) - len(ISOLATION_NOTICE))
    kept: list[str] = []
    used = 0
    must_set = set(must)
    for ln in must + rest:
        if used >= budget:
            break
        # 必留行长文按字符截断保留开头（故障码/单位通常在句首）
        if ln in must_set and used + len(ln) > budget:
            kept.append(ln[:budget - used])
            used = budget
            continue
        if used + len(ln) + 1 > budget:
            continue
        kept.append(ln)
        used += len(ln) + 1
    compressed = system + "\n" + ISOLATION_NOTICE + "\n" + "\n".join(kept)
    return {
        "compressed": compressed,
        "full_chars": len(full or "") + len(system),
        "compressed_chars": len(compressed),
        "token_before": count_tokens(full or "") + count_tokens(system),
        "token_after": count_tokens(compressed),
        "kept_safety": all(s in compressed for s in LOTO_STEPS),
        "kept_codes": [c for c in keep_codes if c in compressed],
        "notice_kept": ISOLATION_NOTICE in compressed,
    }


def cost_of(prompt_tokens: int, completion_tokens: int) -> float:
    return round(prompt_tokens * PRICE_IN + completion_tokens * PRICE_OUT, 6)


def cost_report(records: list[dict]) -> dict:
    """汇总单次诊断全链路 token/成本/缓存命中。"""
    pt = sum(int(r.get("prompt_tokens", 0)) for r in records)
    ct = sum(int(r.get("completion_tokens", 0)) for r in records)
    hits = sum(1 for r in records if r.get("cache_hit"))
    return {
        "diagnoses": len(records),
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": pt + ct,
        "estimated_cost_yuan": cost_of(pt, ct),
        "cache_hits": hits,
        "cache_hit_rate": round(hits / len(records), 4) if records else 0.0,
        "price_basis": {"input_yuan_per_token": PRICE_IN, "output_yuan_per_token": PRICE_OUT,
                        "note": "估算口径，非真实账单"},
    }


def compression_compare(samples: list[dict]) -> dict:
    """三组对比：无压缩无缓存 / 仅压缩 / 压缩+缓存（准确率用 Schema 合规率代理）。"""
    rows = []
    seen: set[str] = set()
    for s in samples:
        q = s.get("query", "")
        rep_full = s.get("report_full", {})
        acc_full = float(rep_full.get("compliance_rate", 0.0))
        comp = compress_prompt(q)
        rep_comp = s.get("report_compressed", rep_full)
        acc_comp = float(rep_comp.get("compliance_rate", 0.0))
        hit = q in seen
        seen.add(q)
        tin = comp["token_before"] if not hit else 0
        tout = 400 if not hit else 0
        rows.append({
            "query": q[:40],
            "no_compress_no_cache": {"tokens": rep_full.get("token_before", comp["token_before"]),
                                      "cost": cost_of(rep_full.get("token_before", comp["token_before"]), 400),
                                      "accuracy": acc_full},
            "compress_only": {"tokens": comp["token_after"], "cost": cost_of(comp["token_after"], 400),
                               "accuracy": acc_comp},
            "compress_and_cache": {"tokens": tin, "cost": cost_of(tin, tout),
                                    "accuracy": acc_comp, "cache_hit": hit},
        })
    avg = lambda key: round(sum(r[key]["cost"] for r in rows) / len(rows), 6) if rows else 0.0
    return {
        "rows": rows,
        "avg_cost": {
            "no_compress_no_cache": avg("no_compress_no_cache"),
            "compress_only": avg("compress_only"),
            "compress_and_cache": avg("compress_and_cache"),
        },
        "accuracy_not_decreased": all(r["compress_only"]["accuracy"] >= r["no_compress_no_cache"]["accuracy"]
                                       for r in rows),
        "cost_basis": "DeepSeek 估算单价，仅用于相对对比；批量评测用确定性逻辑未真调 LLM",
    }
