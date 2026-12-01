# -*- coding: utf-8 -*-
"""阶段核验：把 `run_acceptance.py` 的关键产出读出来，逐项对照（答辩现场用）。

    python -m src.verify.stage_check

输出：每阶段期望 / 实际 / 结论（只读产出，不重跑评测）。
"""
from __future__ import annotations

import os
import sys

from ..runtime import config, env


def _r(rel: str, default=None):
    return config.read_json(os.path.join(env.OUTPUT_DIR, rel), default)


def _l(rel: str) -> list:
    return config.read_jsonl(os.path.join(env.OUTPUT_DIR, rel))


def run(log=print) -> list:
    rows = []

    def add(stage, item, expect, actual, ok):
        rows.append({"stage": stage, "item": item, "expect": expect, "actual": actual,
                     "ok": bool(ok)})
        log("%-4s | %-10s | %-34s | 期望 %s | 实际 %s" % (
            "✅" if ok else "❌", stage, item, expect, actual))

    ds = _r("05_1_monitor/dataset_stats.json", {}) or {}
    add("数据集", "样本规模", ">=100", ds.get("total"), (ds.get("total") or 0) >= 100)
    add("数据集", "可溯源率", ">=95%", ds.get("traceability_verified_rate"),
        (ds.get("traceability_verified_rate") or 0) >= 0.95)
    add("数据集", "复用 02 条数", "100", ds.get("base_ticket02"),
        ds.get("base_ticket02") == 100)

    bcs = _r("05_1_badcase/badcases.json", []) or []
    types = sorted({b.get("defect_type") for b in bcs})
    injected = [b for b in bcs if b.get("injected")]
    add("Badcase", "记录数", ">0", len(bcs), len(bcs) > 0)
    add("Badcase", "覆盖缺陷类型", ">=4 类", "%d 类 %s" % (len(types), types), len(types) >= 4)
    add("Badcase", "受控复现条数", ">=6", len(injected), len(injected) >= 6)
    add("Badcase", "均关联 Trace", "100%",
        sum(1 for b in bcs if b.get("trace_id")) / (len(bcs) or 1),
        all(b.get("trace_id") for b in bcs))
    demo = _r("05_1_badcase/demo_flow.json", {}) or {}
    from ..pipeline.review import closed_loop_passed
    add("Badcase", "演示闭环复测", "通过", "%s / %s" % (
        (demo.get("after") or {}).get("retest_pass"),
        (demo.get("after") or {}).get("status")), closed_loop_passed(demo))

    ab = _r("05_2_eval/retrieval_ab.json", {}) or {}
    d = ab.get("delta") or {}
    add("修复对照", "Hit@1 变化(pp)", ">=0", d.get("hit@1"), (d.get("hit@1") or 0) >= 0)
    add("修复对照", "图谱命中变化(pp)", ">=0", d.get("graph_found_rate"),
        (d.get("graph_found_rate") or 0) >= 0)

    su = _r("05_3_eval/summary.json", {}) or {}
    rag = (su.get("rag") or {}).get("overall") or {}
    for k in ("context_recall", "faithfulness", "answer_relevance"):
        add("RAG", k, ">=阈值", rag.get(k), bool((su.get("rag") or {}).get("pass", {}).get(k)))
    ag = su.get("agent") or {}
    for k, label in (("task_success_rate", "任务成功率"),
                     ("tool_call_success_rate", "工具成功率"),
                     ("structured_output_pass_rate", "结构化合格率"),
                     ("evidence_traceable_rate", "证据可追溯率")):
        add("Agent", label, ">=阈值", ag.get(k), bool((ag.get("checks") or {}).get(k)))
    sf = su.get("safety") or {}
    add("安全", "六项专项", "全通过", "%s/%s" % (sf.get("passed"), sf.get("total")),
        sf.get("all_pass"))

    gate = _r("05_3_eval/gate_result.json", {}) or {}
    add("门禁", "结论三态", "PASS/FAIL/VETO", gate.get("verdict"),
        gate.get("verdict") in ("PASS", "FAIL", "SAFETY_VETO"))
    ci = _r("05_3_eval/ci_status.json", {}) or {}
    add("门禁", "CI 状态", "success/failure", ci.get("state"),
        ci.get("state") in ("success", "failure"))
    add("门禁", "版本绑定", "commit+模型+prompt+kb",
        [bool((gate.get("versions") or {}).get(k)) for k in
         ("git_commit", "model_version", "prompt_version", "kb_version")],
        all((gate.get("versions") or {}).get(k) for k in
            ("git_commit", "model_version", "prompt_version", "kb_version")))

    fly = _r("05_4_flywheel/flywheel.json", {}) or {}
    add("飞轮", "复核+脱敏+入库",
        "APPROVED/命中>0/入库>0",
        "%s / %s / %s" % ((fly.get("reviewed") or {}).get("review_status"),
                          (fly.get("desensitized") or {}).get("masked_rules_hit"),
                          (fly.get("ingested") or {}).get("count")),
        ((fly.get("reviewed") or {}).get("review_status") == "APPROVED"
         and (fly.get("ingested") or {}).get("count", 0) > 0))

    dash = os.path.join(env.DASHBOARD_DIR, "index.html")
    add("监控", "面板快照", "存在", os.path.exists(dash), os.path.exists(dash))
    trace_rows = _l("05_3_eval/eval_results.jsonl")
    add("监控", "Trace 样本", ">0", len(trace_rows), len(trace_rows) > 0)

    ok = sum(1 for r in rows if r["ok"])
    log("")
    log("阶段核验：%d/%d 通过" % (ok, len(rows)))
    config.write_json(os.path.join(env.OUTPUT_DIR, "05_5_acceptance", "stage_check.json"),
                      {"generated_at": env.now_iso(), "passed": ok, "total": len(rows),
                       "rows": rows})
    return rows


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:                                             # noqa: BLE001
        pass
    run()
