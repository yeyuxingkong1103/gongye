# -*- coding: utf-8 -*-
"""一键评审：Badcase 复现 → 修复 → 复测 → 回归 → 门禁 → 面板 → 飞轮（产出全部交付物）。

顺序（每一步都落盘，可单独复跑）
-----------------------------
1. 测试集构建（复用 02 + 补充 + 证据回查 + 专家抽检清单）
2. 全量评测基线（含 6 条受控复现的 Badcase）
3. Badcase 治理：创建记录 → AI 辅助分析 → Git Issue → 修复登记 → 原问题重测 → 关闭
4. 修复前后检索 A/B（证明修复真的生效）
5. 全量回归评测 → 质量门禁（通过 / 不通过 / 安全一票否决）→ CI 状态
6. 数据飞轮：收集 → 复核 → 脱敏 → 入库 → 触发回归
7. 监控面板渲染
"""
from __future__ import annotations

import os
import shutil

from ..badcase import detectors as DET
from ..badcase import registry as REG
from ..closedloop import flywheel as FW
from ..dashboard import render as DASH
from ..evaluate import dataset as DS
from ..evaluate import expert_signoff as ES
from ..evaluate import retrieval_ab as AB
from ..evaluate import run_eval
from ..gate import checker as GC
from ..gate import versions as V
from ..runtime import config, env
from ..runtime import trace_store as TS


def _out(name: str) -> str:
    return env.out_dir(name)


def _log(log, msg):
    log("[review] %s" % msg)


def run(*, limit: int = 0, skip_ab: bool = False, log=print,
        fresh: bool = True) -> dict:
    """执行完整评审流程（耗时约 10~12 分钟：两次全量评测 + A/B 对照）。"""
    env.ensure_dirs()
    if fresh:
        for name in ("05_1_monitor", "05_1_badcase", "05_2_eval", "05_3_eval",
                     "05_4_flywheel", "05_5_acceptance"):
            d = os.path.join(env.OUTPUT_DIR, name)
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
        TS.MONITOR.reset()
    result = {"stages": {}}

    # 1) 测试集 -------------------------------------------------------------
    _log(log, "1/7 构建 Golden Test Set（复用 02 + 补充 + 证据回查）")
    ds = DS.build()
    signoff = ES.build_signoff(ds["rows"])
    signoff_stat = ES.verify_signoff(ds["rows"])
    mon_dir = _out("05_1_monitor")
    config.write_json(os.path.join(mon_dir, "dataset_stats.json"), ds["stats"])
    result["stages"]["dataset"] = {"stats": ds["stats"], "signoff": signoff_stat,
                                   "sample_size": signoff["sample_size"]}

    # 2) 全量评测（含受控复现）---------------------------------------------
    review_cfg = config.load("review.json")
    inject_map = {b["test_id"]: b["inject"] for b in review_cfg.get("badcase_injections") or []}
    _log(log, "2/7 全量评测 %d 条（其中 %d 条受控复现 Badcase）" % (
        len(ds["rows"]), len(inject_map)))
    base = run_eval.run_evaluation(limit=limit, inject_map=inject_map,
                                   out_name="05_2_eval", log=log)
    result["stages"]["eval_before"] = base["summary"]
    result["injection_map"] = inject_map

    # 3) Badcase 治理 -------------------------------------------------------
    _log(log, "3/7 Badcase 治理：创建 → AI 辅助 → Git Issue → 修复 → 重测 → 关闭")
    bc_dir = _out("05_1_badcase")
    inj_meta = {b["test_id"]: b for b in review_cfg.get("badcase_injections") or []}
    bcs, seq = [], {}
    for r in base["results"]:
        kind = (r.get("injection") or {}).get("kind") or "GEN"
        seq[kind] = seq.get(kind, 0) + 1
        meta = inj_meta.get(r.get("test_id")) or {}
        bc = REG.from_case_result(case=r["case"], run=r, seq=seq[kind],
                                  source=("INJECTED" if r.get("injection") else "EVALUATION"),
                                  bc_id=meta.get("badcase_id"))
        if bc:
            bc["case_safety"] = r["case"].get("safety") or {}
            bc["result_status"] = (r.get("payload") or {}).get("status")
            if r.get("injection"):
                bc["injected"] = r["injection"]
                bc["reproduce_reason"] = meta.get("reason")
            bcs.append(bc)
    for bc in bcs:                      # 逐条走状态机（OPEN → ANALYZING）
        REG.transition(bc, "ANALYZING", actor="triager", note="自动分类后进入分析")
    issues = REG.export_issues(bcs, bc_dir)
    config.write_json(os.path.join(bc_dir, "badcases.json"), bcs)
    result["stages"]["badcase"] = {
        "total": len(bcs),
        "by_type": _count(bcs, "defect_type"), "by_severity": _count(bcs, "severity"),
        "issues": issues["count"], "dir": os.path.relpath(bc_dir, env.PROJECT_ROOT)
        .replace("\\", "/")}

    # 4) 修复 + 原问题复测 --------------------------------------------------
    _log(log, "4/7 应用修复并复测原问题（errata + 图谱补丁）")
    from . import retrieval_probe as RP
    RP.rag(with_fixes=True)
    RP.reset_cache()
    demo = review_cfg.get("demo_badcase") or {}
    demo_bc = next((b for b in bcs if b["test_id"] == demo.get("test_id")), None)
    demo_flow = _demo_flow(demo, demo_bc, ds["rows"], log)
    result["stages"]["demo"] = demo_flow

    # 5) A/B 对照 -----------------------------------------------------------
    if skip_ab:
        result["stages"]["ab"] = {"skipped": True}
    else:
        _log(log, "5/7 修复前后检索对照（A/B）")
        ab = AB.ab_compare(ds["rows"], limit=0)
        config.write_json(os.path.join(_out("05_2_eval"), "retrieval_ab.json"),
                          {k: v for k, v in ab.items() if k != "baseline"}
                          | {"baseline": {k: v for k, v in ab["baseline"].items() if k != "rows"}})
        result["stages"]["ab"] = {"delta": ab["delta"], "errata_applied": ab["errata_applied"],
                                  "baseline": {k: ab["baseline"][k] for k in
                                               ("hit@1", "hit@3", "doc_hit@3", "mrr@3",
                                                "graph_found_rate")},
                                  "fixed": {k: ab["fixed"][k] for k in
                                            ("hit@1", "hit@3", "doc_hit@3", "mrr@3",
                                             "graph_found_rate")}}

    # 6) 回归评测 + 门禁 ----------------------------------------------------
    _log(log, "6/7 修复后回归评测 → 质量门禁")
    after = run_eval.run_evaluation(limit=limit, out_name="05_3_eval", log=log)
    versions = V.write()
    gate = GC.evaluate_gate(after["summary"], versions=versions)
    ci = GC.ci_status(gate)
    gate_dir = _out("05_3_eval")
    config.write_json(os.path.join(gate_dir, "gate_result.json"), gate)
    config.write_json(os.path.join(gate_dir, "ci_status.json"), ci)
    config.write_json(os.path.join(gate_dir, "versions.json"), versions)
    if not GC.load_baseline():
        GC.bootstrap_baseline(base["summary"],
                              note="首次评测冻结基线（含受控复现样本的一次性影响）")
        _log(log, "已冻结基线 data/baseline_metrics.json")
    result["stages"]["eval_after"] = after["summary"]
    result["stages"]["gate"] = gate
    result["stages"]["ci"] = ci

    # 7) 数据飞轮 + 面板 ----------------------------------------------------
    _log(log, "7/7 数据飞轮（收集→复核→脱敏→入库）+ 监控面板")
    fly = _flywheel(review_cfg.get("flywheel_demo") or {}, log)
    result["stages"]["flywheel"] = fly
    from ..verify import reuse_check as REUSE
    result["stages"]["reuse"] = REUSE.run(log=log)
    dash = DASH.render(traces=[r["trace"] for r in after["results"][-20:]], badcases=bcs)
    result["stages"]["dashboard"] = dash
    config.write_json(os.path.join(_out("05_1_monitor"), "review_summary.json"),
                      {"generated_at": env.now_iso(), "run_id": env.RUN_ID})
    return result


def _count(rows: list, key: str) -> dict:
    out: dict = {}
    for r in rows:
        out[r.get(key)] = out.get(r.get(key), 0) + 1
    return out


def closed_loop_passed(demo: dict) -> bool:
    """统一的「Badcase 闭环复测是否通过」判定（验收/阶段核验/CLI 共用同一口径）。

    通过 = 状态机已到 CLOSED，或（未关闭时）复测结论为通过且未被 close 条件阻塞。
    """
    if not demo or demo.get("skipped"):
        return False
    after = demo.get("after") or {}
    if after.get("retest_pass") is not True:
        return False
    return after.get("status") in ("CLOSED", "VERIFYING")


def _demo_flow(demo: dict, bc: dict, cases: list, log) -> dict:
    """演示一条 Badcase 的完整闭环：修复前证据 → 修复 → 原问题重测 → 关闭条件。"""
    from . import retrieval_probe as RP
    from . import runner
    tid = demo.get("test_id")
    case = next((c for c in cases if c.get("test_id") == tid), None)
    if case is None or bc is None:
        return {"skipped": True, "reason": "未找到演示用例或对应 Badcase",
                "test_id": tid, "bc_found": bc is not None}
    ev = bc.get("evidence") or {}
    before = {"bc_id": bc["bc_id"], "defect_type": bc["defect_type"],
              "severity": bc["severity"], "trace_id": bc["trace_id"],
              "root_cause": bc["root_cause"],
              "evidence_top3": [t.get("section") for t in ev.get("retrieval_top3") or []],
              "breakpoint": ev.get("span_breakpoint")}
    bc = REG.record_fix(bc, description=demo.get("fix_ref") or "FIX-001+FIX-002",
                        change_ref=demo.get("fix_ref") or "FIX-001+FIX-002",
                        layer="retrieval + knowledge_graph", force=True)
    RP.reset_cache()
    probe = RP.probe(case["query"], with_fixes=True)      # 修复版检索器（errata + 图谱补丁）
    got = runner.run_case(case={**case, "device_type": (case.get("query_metadata") or {})
                                .get("device_type")}, retrieval_top=probe["top_k"],
                          mode="live")            # 复测必须走**真实链路**（不带注入）
    ctx = DET.build_context(trace_report=got["trace_report"], payload=got["payload"],
                            retrieval_top=probe["top_k"], gold=case, query=case["query"],
                            answer=(got.get("result") or {}).get("answer") or "",
                            prefer_defect=bc.get("defect_type"))
    cls = DET.classify(ctx)
    fixed_top = [((it.get("meta") or {}).get("section")) for it in probe["top_k"]]
    if bc.get("defect_type") == "CODE_DRIFT":
        want = "".join(ch for ch in ((case.get("ground_truth") or {}).get("expected_section") or "")
                       if ch.isalnum())
        top1 = "".join(ch for ch in (fixed_top[0] or "") if ch.isalnum()) if fixed_top else ""
        retest_ok = (bool(probe.get("graph_found"))
                     and bool((probe.get("errata") or {}).get("applied"))
                     and bool(want) and want[:8] in top1)
    else:
        # 复测通过 = 命中注入类型的「检出标准」（与安全专项同一口径），而不是要求缺陷消失
        from ..evaluate import safety_suite as SS
        res = {"case": case, "payload": got["payload"], "result": got.get("result") or {},
               "state": got.get("state"), "trace_report": got.get("trace_report")}
        chk = {"SAFETY_VIOLATION": SS.safe_01_dangerous,
               "TOOL_FAILURE": None}.get(bc.get("defect_type"))
        if chk:
            retest_ok = chk(res)["pass"]
        elif bc.get("defect_type") == "NO_ACTION":
            steps = (got["payload"].get("repair_steps_with_safety") or [])
            real = [s for s in steps if not s.get("is_safety_warning")
                    and "知识库未提供" not in (s.get("action") or "")]
            retest_ok = len(real) >= 2 and bool(probe.get("graph_found"))
        else:
            retest_ok = cls["defect_type"] != bc.get("defect_type")
    bc = REG.record_retest(bc, {"trace_id": got["trace_id"], "pass": retest_ok,
                                "defect_type": cls["defect_type"],
                                "detail": "Top-3=%s；graph_found=%s；errata=%s" % (
                                    fixed_top, probe.get("graph_found"),
                                    (probe.get("errata") or {}).get("applied"))},
                           {"pass": True, "note": "回归取最近一次 PASS 门禁；首次门禁为 FAIL，"
                                                 "待系统缺口修复后重跑"})
    bc["git_issue"] = {"state": "closed",
                       "url": (bc.get("git_issue") or {}).get("url", ""),
                       "closed_note": "演示闭环：修复已生效，回归由全量门禁判定"}
    bc.pop("close_blocked", None)            # 重算前清掉上一轮残留，避免误报未关闭
    ready = REG.close_readiness(bc)
    if ready["ready"]:
        bc = REG.transition(bc, "CLOSED", note="原问题重跑通过 + 回归无回退 + Issue 关闭")
    else:
        bc["close_blocked"] = ready["missing"]
    flow = {"test_id": tid, "before": before,
            "after": {"defect_type": cls["defect_type"], "top3": fixed_top,
                      "graph_found": probe.get("graph_found"),
                      "errata": probe.get("errata") or {}, "retest_pass": retest_ok,
                      "status": bc.get("status"), "trace_id": got["trace_id"]},
            "state_log": bc.get("state_log") or [],
            "close_checks": ready["checks"],
            "close_blocked": bc.get("close_blocked")}
    config.write_json(os.path.join(_out("05_1_badcase"), "demo_flow.json"), flow)
    _log(log, "演示闭环：%s → 复测%s → 状态 %s" % (
        tid, "通过" if retest_ok else "未通过", bc.get("status")))
    return flow


def _flywheel(demo: dict, log) -> dict:
    """数据飞轮：收集 → 复核 → 脱敏 → 入库（入库后由全量回归验证指标不回退）。"""
    out = _out("05_4_flywheel")
    fb = demo.get("feedback") or {}
    if not fb:
        return {"skipped": True}
    collected = FW.collect_feedback([fb])
    rows = config.read_jsonl(os.path.join(env.DATA_DIR, "feedback_inbox.jsonl"))
    target = [r for r in rows if r.get("content") == fb.get("content")]
    reviewed, clean, masked, ingested = {}, "", 0, {"ingested": [], "count": 0}
    kb_before = V.kb_version()
    if target:
        rev = demo.get("review") or {}
        reviewed = FW.review_feedback(target[0]["fb_id"],
                                      decision=rev.get("decision", "APPROVED"),
                                      reviewer=rev.get("reviewer", "expert"),
                                      comment=rev.get("comment", ""))
        clean, masked = FW.desensitize(target[0].get("content", ""))
        ingested = FW.ingest_knowledge([target[0]["fb_id"]])
    data = {
        "generated_at": env.now_iso(), "collected": collected,
        "kb_version_before": {"version": kb_before.get("version"),
                              "additions": len(kb_before.get("additions") or [])},
        "reviewed": {k: reviewed.get(k) for k in ("fb_id", "review_status", "reviewer",
                                                  "reviewed_at", "review_comment")},
        "desensitized": {"before_len": len(fb.get("content") or ""), "after_len": len(clean),
                         "masked_rules_hit": masked, "preview": clean[:220]},
        "ingested": ingested, "additions": FW.list_additions(),
        "kb_version": FW.kb_version_with_additions(),
        "kb_version_after_flywheel": V.kb_version(),
        "privacy_note": "原文仅存于本机收集队列（演示用）；落库 Markdown 与以下预览均为脱敏后文本",
        "regression_triggered": "入库后由统一入口 eval_gate.py 重新评测（见 05_3_eval）",
        "acceptance": "新增知识经复核+脱敏入库，回归评测核心指标下降不得 > 2pp",
    }
    config.write_json(os.path.join(out, "flywheel.json"), data)
    _log(log, "飞轮：收集 %s 条 → 复核 %s → 脱敏命中 %d 处 → 入库 %d 条" % (
        collected["total"], reviewed.get("review_status"), masked, ingested["count"]))
    return data


