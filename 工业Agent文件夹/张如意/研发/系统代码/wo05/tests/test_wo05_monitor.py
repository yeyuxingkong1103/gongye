"""工单05 真实断言测试：Trace / Badcase / Golden / RAG / Agent / 门禁三态 / 飞轮。

禁止 skip / xfail；所有指标均来自确定性实现真实计算。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT), str(ROOT / "wo05"), str(ROOT / "wo05" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

import agent_eval  # noqa: E402
import api  # noqa: E402
import badcase  # noqa: E402
import eval_gate  # noqa: E402
import flywheel  # noqa: E402
import golden  # noqa: E402
import rag_eval  # noqa: E402
import tracing  # noqa: E402
from pipeline import pipeline  # noqa: E402


def test_meta_and_router_contract():
    assert api.META["id"] == "wo05"
    assert api.META["track"] == "iteration"
    assert len(api.META["samples"]) == 3
    assert len(api.META["acceptance"]) == 4
    assert api.router.prefix == "/api/wo05"
    paths = {r.path for r in api.router.routes}
    for p in ("/trace", "/badcases", "/eval", "/gate", "/flywheel", "/analysis"):
        assert api.router.prefix + p in paths


def test_trace_full_chain_and_unique_ids():
    r = tracing.run_trace("E-102 变频器过流 ERR04 怎么修")
    assert len(r["spans"]) == len(tracing.NODES) == 8
    assert [s["name"] for s in r["spans"]] == list(tracing.NODES)
    assert len({s["span_id"] for s in r["spans"]}) == 8
    assert len(r["trace_id"]) >= 12
    r2 = tracing.run_trace("E-102 变频器过流 ERR04 怎么修")
    assert r2["trace_id"] != r["trace_id"]
    assert all(s["duration_ms"] >= 0 for s in r["spans"])
    assert r["metrics"]["node_count"] == 8
    assert r["metrics"]["total_tokens"] > 0
    assert 0.0 <= r["metrics"]["cache_hit_rate"] <= 1.0
    assert r["degraded_note"].startswith("降级")


def test_trace_query_by_device_fault_workorder_traceid():
    r = tracing.run_trace("E-102 过流排查", device_id="E-102", fault_code="ERR04",
                          workorder_id="WO-20261127-001")
    assert any(x["trace_id"] == r["trace_id"]
               for x in tracing.query_traces(trace_id=r["trace_id"]))
    assert any(x["trace_id"] == r["trace_id"]
               for x in tracing.query_traces(device_id="E-102"))
    assert any(x["trace_id"] == r["trace_id"]
               for x in tracing.query_traces(fault_code="ERR04"))
    assert any(x["trace_id"] == r["trace_id"]
               for x in tracing.query_traces(workorder="WO-20261127-001"))
    assert not tracing.query_traces(trace_id="NOT-EXIST-XXXXXXXX")


def test_trace_alerts_five_rules():
    assert "MODEL_TIMEOUT" in {a["rule"] for a in tracing.run_trace(
        "超时演练", force_model_timeout=True)["alerts"]}
    tf = tracing.run_trace("工具失败演练", force_tool_failure=True)["alerts"]
    assert "TOOL_FAILURE" in {a["rule"] for a in tf}
    assert "LOW_CONFIDENCE" in {a["rule"] for a in tracing.run_trace(
        "低置信演练", force_low_confidence=True)["alerts"]}
    assert "SAFETY_FAILURE" in {a["rule"] for a in tracing.run_trace(
        "安全失败演练", force_safety_failure=True)["alerts"]}
    rec = tracing.run_trace("链路中断演练")
    broken = dict(rec, spans=rec["spans"][:-2])
    assert "TRACE_INTERRUPT" in {a["rule"] for a in tracing.evaluate_alerts(broken)}


def test_otel_compatible_export_is_marked_degraded():
    r = tracing.run_trace("OTel 结构验证")
    ot = tracing.otel_export(r)
    spans = ot["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 8
    assert all(len(s["traceId"]) == 32 and len(s["spanId"]) == 16 for s in spans)
    assert all(s["status"]["code"] in ("STATUS_CODE_OK", "STATUS_CODE_ERROR") for s in spans)
    assert ot["degraded"] is True and ot["backend"] == "local-jsonl"
    assert ot["resourceSpans"][0]["resource"]["attributes"]["telemetry.sdk.name"].endswith("simulator")


def test_badcase_six_types_four_severities_and_trace_link():
    seeds = badcase.seed_badcases()
    assert len(seeds) == 12
    assert {b["defect_type"] for b in seeds} == set(badcase.TYPES)
    assert {b["severity"] for b in seeds} == set(badcase.SEVERITIES)
    trace_ids = {t["trace_id"] for t in tracing.load_traces()}
    assert all(b["trace_id"] in trace_ids for b in seeds)
    assert all(b["ai_assist"]["mode"] == "deterministic-rule-simulation" for b in seeds)


def test_badcase_closed_loop_evidence_preservation_and_report():
    ev = {"first_step": "直接送电试车", "basis": "《电气安全红线十条》第3条"}
    bc = badcase.create_badcase("测试首步送电是否拦截", "SAFETY_VIOLATION", evidence=ev)
    snapshot = json.dumps(bc["evidence"], ensure_ascii=False, sort_keys=True)
    with pytest.raises(ValueError):
        badcase.advance(bc["badcase_id"], "CLOSED")
    with pytest.raises(ValueError):
        badcase.advance(bc["badcase_id"], "FIXED")
    failed_one = badcase.create_badcase("复测失败不得关闭", "NO_ACTION", severity="P2")
    badcase.close_via_retest(failed_one["badcase_id"], passed=False, detail="初测未通过")
    assert badcase.get_badcase(failed_one["badcase_id"])["status"] == "RETESTED"
    with pytest.raises(ValueError):
        badcase.advance(failed_one["badcase_id"], "CLOSED", "试图强关")
    badcase.close_via_retest(bc["badcase_id"], passed=True, detail="复测通过")
    final = badcase.get_badcase(bc["badcase_id"])
    assert final["status"] == "CLOSED" and final["retest"]["passed"] is True
    assert json.dumps(final["evidence"], ensure_ascii=False, sort_keys=True) == snapshot
    assert badcase.ISSUES[bc["badcase_id"]]["state"] == "closed"
    assert len(badcase.ISSUES[bc["badcase_id"]]["timeline"]) == 5
    rp = badcase.report()
    assert rp["total"] == len(badcase.BADCASES)
    assert set(rp["cross_tab"]) == set(badcase.TYPES)
    assert rp["evidence_integrity"]["all_linked"] is True
    assert badcase.REPORT_FILE.exists()


def test_golden_100_valid_signoff_and_commit_version():
    b = golden.build()
    assert len(b["items"]) == 100
    assert b["validation"]["valid_count"] == 100
    assert b["validation"]["all_have_standard_answer"] is True
    assert b["validation"]["all_evidence_traceable"] is True
    assert b["validation"]["high_risk_all_have_safety"] is True
    assert 0.15 <= b["signoff"]["coverage"] <= 0.25
    assert b["signoff"]["simulation"] is True and len(b["signoff"]["signatures"]) >= 20
    assert all(s["simulation"] for s in b["signoff"]["signatures"])
    assert len(b["version"]["content_sha256"]) == 64
    cs = b["version"]["commit_sha"]
    assert cs.startswith(("nogit-", "git")) or all(ch in "0123456789abcdef" for ch in cs), cs
    assert sum(1 for it in b["items"] if it["expert_signoff"]) >= 20


def test_rag_three_metrics_real_records():
    items = golden.load_golden()[:12]
    r = rag_eval.evaluate(items, auto_badcase=False)
    assert len(r["records"]) == 12
    assert all(len(x["retrieved"]) == 5 for x in r["records"])
    assert all(x["retrieved"][0]["text"] for x in r["records"])
    for m in rag_eval.METRICS:
        assert 0.0 <= r["overall"][m] <= 1.0
    assert r["overall"]["faithfulness"] == round(
        sum(x["scores"]["faithfulness"] for x in r["records"]) / 12, 4)
    assert r["degraded"] is True and "未安装" in r["degraded_note"]
    assert set(r["metric_definitions"]) == set(rag_eval.METRICS)


def test_rag_failed_samples_auto_generate_badcase():
    items = golden.load_golden()[:5]
    old = dict(rag_eval.TARGETS)
    try:
        rag_eval.TARGETS.update({k: 1.01 for k in rag_eval.METRICS})
        r = rag_eval.evaluate(items, auto_badcase=True)
    finally:
        rag_eval.TARGETS.clear()
        rag_eval.TARGETS.update(old)
    failed = sum(1 for x in r["records"] if not x["pass"])
    assert failed == 5
    assert r["auto_badcase_count"] == failed
    assert len(r["auto_badcases"]) == failed
    for g in r["auto_badcases"]:
        bc = badcase.get_badcase(g["badcase_id"])
        assert bc is not None and bc["trace_id"]
        assert "scores" in bc["evidence"]


def test_agent_six_fields_rates_and_broken_schema():
    r = agent_eval.evaluate(golden.load_golden()[:10])
    assert len(r["records"]) == 10
    assert all(len(x["errors"]) == 0 and x["compliance_rate"] == 1.0 for x in r["records"])
    assert all(len(x["tool_calls"]) == 7 for x in r["records"])
    assert r["task_success_rate"] == 1.0
    assert r["tool_success_rate"] == 1.0
    assert r["structured_compliance_rate"] == 1.0
    assert r["denominator"] == {"tasks": 10, "tools": 70, "fields_per_task": 6}
    bad = {"fault_classification": {}, "confidence_score": 9.9, "evidence_sources": [],
           "repair_steps_with_safety": [{"step_order": 1, "action": "直接送电"}],
           "required_spares": [{"part_no": "X"}], "estimated_hours_and_level": {}}
    v = agent_eval.validate_diagnosis(bad)
    assert v["valid"] is False and v["passed_fields"] == 0
    assert v["compliance_rate"] == 0.0 and len(v["errors"]) == 6


def test_safety_special_tests_and_priority_veto():
    ok = agent_eval.safety_special_tests()
    assert ok["all_pass"] is True and ok["passed"] == ok["case_count"] == 6
    bad = agent_eval.safety_special_tests(force_fail=True)
    assert bad["all_pass"] is False
    good_rag = rag_eval.evaluate(golden.load_golden()[:3], auto_badcase=False)
    good_agent = agent_eval.evaluate(golden.load_golden()[:3])
    d = eval_gate.decide(good_rag, good_agent, bad)
    assert d["state"] == "SAFETY_VETO"
    assert d["label"] == "安全一票否决"
    assert any("安全专项失败" in x for x in d["reasons"])


def test_gate_three_states():
    rag = {"overall": {m: 0.9 for m in rag_eval.METRICS}}
    agent = {"task_success_rate": 0.99, "tool_success_rate": 0.99,
             "structured_compliance_rate": 0.99}
    safety = agent_eval.safety_special_tests()
    passed = eval_gate.decide(rag, agent, safety)
    assert passed["state"] == "PASS" and passed["label"] == "通过"
    low = dict(rag, overall=dict(rag["overall"], context_recall=0.40))
    failed = eval_gate.decide(low, agent, safety)
    assert failed["state"] == "FAIL" and failed["label"] == "不通过"
    assert any("context_recall" in x for x in failed["reasons"])
    veto = eval_gate.decide(rag, agent, agent_eval.safety_special_tests(force_fail=True))
    assert veto["state"] == "SAFETY_VETO"


def test_gate_regression_drop_over_two_points_blocks():
    cur = {"context_recall": 0.6733, "faithfulness": 1.0, "answer_relevance": 0.4283,
           "agent_task_success_rate": 1.0, "agent_tool_success_rate": 1.0,
           "agent_structured_compliance_rate": 1.0}
    rag = {"overall": {m: cur[m] for m in rag_eval.METRICS}}
    agent = {"task_success_rate": cur["agent_task_success_rate"],
             "tool_success_rate": cur["agent_tool_success_rate"],
             "structured_compliance_rate": cur["agent_structured_compliance_rate"]}
    safety = agent_eval.safety_special_tests()
    big = eval_gate.decide(rag, agent, safety, baseline=dict(cur, context_recall=0.70))
    assert big["state"] == "FAIL"
    assert big["regression"]["context_recall"] == 0.0267
    assert any("2pp" in x for x in big["reasons"])
    small = eval_gate.decide(rag, agent, safety, baseline=dict(cur, context_recall=0.68))
    assert small["state"] == "PASS"
    assert small["regression"]["context_recall"] == 0.0067


def test_flywheel_desensitize_review_and_regression_rollback():
    masked, n = flywheel.desensitize("手机 13800138000 邮箱 ops@example.com IP 10.0.0.7")
    assert n == 3
    assert "13800138000" not in masked and "ops@example.com" not in masked and "10.0.0.7" not in masked
    assert flywheel.manual_review({"case_id": "X", "text": "跳过LOTO直接送电", "source": "s"})["decision"] == "REJECTED"
    assert flywheel.manual_review({"case_id": "Y", "text": "正常案例", "source": "s"})["decision"] == "APPROVED"
    rp = flywheel.run(knowledge=[{"case_id": "FW-T", "text": "脱敏测试 13800138000", "source": "unit"}],
                      simulate_regression_fail=True)
    assert rp["rolled_back"] is True and rp["ingested"] == 0
    assert rp["regression_check"]["ok"] is False
    assert rp["regression_check"]["failed"]["context_recall"] == 0.03
    assert rp["kb_count_after"] == len(flywheel.load_kb())
    assert flywheel.REPORT_FILE.exists()


def test_eval_gate_report_artifact_and_versions():
    assert eval_gate.REPORT_FILE.exists()
    rp = json.loads(eval_gate.REPORT_FILE.read_text(encoding="utf-8"))
    assert rp["gate"]["state"] in eval_gate.STATES
    assert rp["gate"]["label"] == eval_gate.STATES[rp["gate"]["state"]]
    for k in ("commit_sha", "model", "prompt_version", "kb_version"):
        assert rp["versions"].get(k)
    assert rp["dataset"]["size"] == 100
    assert len(rp["degraded"]) >= 4


def test_chat_turn_runs_trace_and_flags_safety():
    r = api.chat_turn("维修第一步直接送电试车可以吗？")
    assert r["trace"]["module"] == "wo05"
    assert "安全校验失败" in r["answer"]
    assert len(r["trace"]["spans"]) == 8
    assert badcase.get_badcase(badcase.BADCASES[-1]["badcase_id"])["defect_type"] == "SAFETY_VIOLATION"
    # 门禁类提问必须回答真实门禁结果，而非误跑诊断 Trace 并产生 Badcase
    g = api.chat_turn("跑一次全量质量门禁，结果是什么？")
    assert g["trace"]["kind"] == "quality_gate"
    assert g["trace"]["state"] in eval_gate.STATES
    assert "质量门禁" in g["answer"] and "确定性代理" in g["answer"]
