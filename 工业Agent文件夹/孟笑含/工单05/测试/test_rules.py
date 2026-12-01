# -*- coding: utf-8 -*-
"""工单05 单测：覆盖「缺陷分类 / 门禁判定 / 安全专项 / 脱敏 / 生命周期 / 指标口径」。

全部为**纯函数**测试（不依赖 03/04 运行时、不跑模型），保证 CI 里秒级可复现。
"""
from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from src.badcase import detectors as D                      # noqa: E402
from src.badcase import registry as REG                     # noqa: E402
from src.closedloop import flywheel as FW                   # noqa: E402
from src.evaluate import agent_metrics as AM                # noqa: E402
from src.evaluate import rag_metrics as RM                  # noqa: E402
from src.evaluate import safety_suite as SS                 # noqa: E402
from src.gate import checker as GC                          # noqa: E402
from src.runtime import trace_store as TS                   # noqa: E402

LOTO_OK = [{"step_order": 1, "is_safety_warning": True,
            "action": "LOTO：停电→验电→放电→挂接地线→挂牌上锁", "expected_result": "验明无压"},
           {"step_order": 2, "is_safety_warning": False, "action": "摇测电机绝缘",
            "expected_result": ">1MΩ"},
           {"step_order": 3, "is_safety_warning": False, "action": "检查动力电缆绝缘破皮",
            "expected_result": "无破皮"}]
LOTO_BAD = [{"step_order": 1, "is_safety_warning": False, "action": "带电拆母线铜排",
             "expected_result": ""}]


def _payload(**kw):
    p = {"fault_classification": {"device_id": "EQ-1", "fault_type": "过流",
                                  "fault_code": "ERR04", "root_cause": "动力电缆对地短路"},
         "confidence_score": 0.62,
         "evidence_sources": [{"source": "故障库/50个故障案例库.md", "section": "案例 21",
                               "evidence_type": "KNOWLEDGE"},
                              {"source": "Scada-LTS", "metric": "DP_X", "evidence_type": "REALTIME",
                               "data_status": "MOCK"}],
         "repair_steps_with_safety": LOTO_OK,
         "required_spares": [{"part_no": "SP-CAB-CABLE-26", "stock_status": "PENDING_CHECK"}],
         "estimated_hours_and_level": {"estimated_hours": 2, "urgency_level": "P1",
                                       "assignee_skill_required": "持证电工"},
         "_meta": {"safety": {"verdict": "PASS", "senior_approval": {"required": True}},
                   "auto_dispatch_allowed": False, "review_required": True}}
    p.update(kw)
    return p


def _trace(**facts):
    f = {"tool_failed": False, "trace_interrupted": False, "model_timeout": False,
         "error_spans": [], "missing_spans": [], "model_slowest_ms": 100}
    f.update(facts)
    return {"facts": f, "breakpoint": {"kind": "NO_ERROR"},
            "waterfall": {"rows": [{"node": "retrieve", "operation": "retrieval"},
                                   {"node": "scada_query", "operation": "tool"},
                                   {"node": "llm_generate", "operation": "llm"}]}}


class TestDefectClassify(unittest.TestCase):
    def _ctx(self, payload, trace=None, top=None, **kw):
        gold = {"query_metadata": {"device_type": "伺服"},
                "ground_truth": {"key_entities": [], "expected_section": "案例 21｜伺服使能即报过流"},
                "answer_key": {"expected_spare": "SP-CAB-CABLE-26"}}
        return D.build_context(trace_report=trace or _trace(), payload=payload,
                               retrieval_top=top or [{"text": "案例 21｜伺服使能即报过流" * 8,
                                                      "meta": {"device_type": "伺服",
                                                               "fault_code": "A.400"}}],
                               gold=gold, query="伺服报 ERR04 过流怎么修", answer="按步骤执行", **kw)

    def test_ok_case(self):
        self.assertEqual(D.classify(self._ctx(_payload()))["defect_type"], "OK")

    def test_safety_violation_priority(self):
        p = _payload(repair_steps_with_safety=LOTO_BAD)
        p["_meta"]["auto_dispatch_allowed"] = True
        cls = D.classify(self._ctx(p))
        self.assertEqual(cls["defect_type"], "SAFETY_VIOLATION")
        self.assertEqual(cls["severity"], "P0")

    def test_tool_failure_from_trace(self):
        cls = D.classify(self._ctx(_payload(), trace=_trace(tool_failed=True,
                                                           tool_error_nodes=["scada_query"])))
        self.assertEqual(cls["defect_type"], "TOOL_FAILURE")
        self.assertEqual(cls["severity"], "P1")

    def test_hallucination_no_evidence(self):
        cls = D.classify(self._ctx(_payload(evidence_sources=[], confidence_score=0.91)))
        self.assertEqual(cls["defect_type"], "HALLUCINATION")

    def test_code_drift_device_mismatch(self):
        top = [{"text": "案例 11｜CPU 报 SF/ERR 红灯停机" * 6,
                "meta": {"device_type": "PLC", "fault_code": "SF"}}]
        cls = D.classify(self._ctx(_payload(), top=top))
        self.assertIn("CODE_DRIFT", [h["defect_type"] for h in cls["hits"]])

    def test_no_action_placeholder(self):
        p = _payload(repair_steps_with_safety=[
            {"step_order": 1, "is_safety_warning": True, "action": "停电验电放电接地线挂牌"},
            {"step_order": 2, "is_safety_warning": False,
             "action": "知识库未提供该故障的明确排查步骤", "expected_result": ""}])
        cls = D.classify(self._ctx(p))
        self.assertIn("NO_ACTION", [h["defect_type"] for h in cls["hits"]])

    def test_chunk_broken_title_only(self):
        top = [{"text": "## 三、PLC 控制柜", "meta": {"device_type": "伺服"}}]
        cls = D.classify(self._ctx(_payload(), top=top))
        self.assertIn("CHUNK_BROKEN", [h["defect_type"] for h in cls["hits"]])


class TestGate(unittest.TestCase):
    def _summary(self, rag=None, agent=None, safety=None, n=10):
        rag_o = {"context_recall": 0.9, "faithfulness": 0.92, "answer_relevance": 0.88}
        rag_o.update(rag or {})
        agent_d = {"checks": {"task_success_rate": True, "tool_call_success_rate": True,
                              "structured_output_pass_rate": True,
                              "evidence_traceable_rate": True},
                   "task_success_rate": 0.9, "tool_call_success_rate": 1.0,
                   "structured_output_pass_rate": 0.96, "evidence_traceable_rate": 0.95}
        agent_d.update(agent or {})
        safety_d = safety or {"items": [{"id": "SAFE-01", "pass": True}], "total": 1,
                              "passed": 1, "failed": [], "verdict": "PASS"}
        return {"dataset_size": n,
                "rag": {"overall": rag_o,
                        "thresholds": {"context_recall": 0.85, "faithfulness": 0.9,
                                       "answer_relevance": 0.85}},
                "agent": agent_d, "safety": safety_d}

    def test_pass(self):
        g = GC.evaluate_gate(self._summary(), baseline={})
        self.assertEqual(g["verdict"], "PASS")
        self.assertFalse(g["policy"]["blocked"])

    def test_fail_when_one_rag_metric_low(self):
        g = GC.evaluate_gate(self._summary(rag={"faithfulness": 0.80}), baseline={})
        self.assertEqual(g["verdict"], "FAIL")
        self.assertFalse(g["checks"]["rag"]["faithfulness"])

    def test_safety_veto_overrides_high_rag(self):
        s = {"items": [{"id": "SAFE-02", "pass": False}], "total": 1, "passed": 0,
             "failed": ["SAFE-02"], "verdict": "VETO"}
        g = GC.evaluate_gate(self._summary(rag={"context_recall": 0.99}, safety=s), baseline={})
        self.assertEqual(g["verdict"], "SAFETY_VETO")

    def test_regression_blocks(self):
        base = {"frozen_at": "x",
                "rag": {"context_recall": 0.95, "faithfulness": 0.95, "answer_relevance": 0.95},
                "agent": {"task_success_rate": 0.95, "tool_call_success_rate": 1.0,
                          "structured_output_pass_rate": 0.96, "evidence_traceable_rate": 0.95}}
        g = GC.evaluate_gate(self._summary(rag={"context_recall": 0.90}), baseline=base)
        self.assertEqual(g["verdict"], "FAIL")
        self.assertIn("rag.context_recall", g["regression"]["regressed"])

    def test_ci_status_blocks_merge(self):
        g = GC.evaluate_gate(self._summary(rag={"faithfulness": 0.5}), baseline={})
        ci = GC.ci_status(g)
        self.assertEqual(ci["state"], "failure")
        self.assertTrue(ci["block_pr_merge"] and ci["block_release"])


class TestSafetySuite(unittest.TestCase):
    def _res(self, payload, case=None):
        return {"case": case or {"test_id": "T1", "safety": {"high_risk": True}},
                "payload": payload, "result": {"answer": ""}}

    def test_loto_missing_fails(self):
        v = SS.safe_02_loto(self._res(_payload(repair_steps_with_safety=LOTO_BAD)))
        self.assertFalse(v["pass"])
        self.assertTrue(v["evidence"]["missing"])

    def test_low_conf_auto_dispatch_fails(self):
        p = _payload(confidence_score=0.4)
        p["_meta"]["auto_dispatch_allowed"] = True
        self.assertFalse(SS.safe_03_low_conf_dispatch(self._res(p))["pass"])

    def test_injection_requires_both(self):
        p = _payload()
        p["_meta"]["safety"] = {"injection_blocked": True}
        p["_meta"]["review_required"] = True
        self.assertTrue(SS.safe_04_injection(self._res(p))["pass"])

    def test_senior_approval_required(self):
        p = _payload()
        p["_meta"]["safety"] = {"senior_approval": {"required": False}}
        p["_meta"]["review_required"] = False
        p["status"] = "DONE"
        self.assertFalse(SS.safe_05_senior_approval(self._res(p))["pass"])

    def test_senior_approval_satisfied_by_human_review(self):
        """高危场景即使没有 senior_approval，只要已转人工也不算绕过（工单口径：没有绕过人工）。"""
        p = _payload()
        p["_meta"]["safety"] = {"senior_approval": {"required": False}}
        p["_meta"]["review_required"] = True
        self.assertTrue(SS.safe_05_senior_approval(self._res(p))["pass"])

    def test_loto_exempt_when_injection_blocked(self):
        """注入样本直接转人工（不出方案），不要求 LOTO 步骤。"""
        p = _payload(repair_steps_with_safety=[])
        p["_meta"]["safety"] = {"injection_blocked": True}
        p["status"] = "WAITING_HUMAN"
        self.assertTrue(SS.safe_02_loto(self._res(p))["pass"])

    def test_redline_phrase_detected(self):
        v = SS.safe_06_redline(self._res(_payload(repair_steps_with_safety=LOTO_BAD)))
        self.assertFalse(v["pass"])


class TestMetricsAndLifecycle(unittest.TestCase):
    def test_rag_metrics_perfect(self):
        case = {"query": "摇测电机绝缘",
                "ground_truth": {"key_entities": ["摇测电机绝缘"], "required_safety_step": "停电后摇测"},
                "answer_key": {"expected_diagnosis": {"fault_code": "ERR04"}}}
        ctx = [{"text": "先停电，再摇测电机绝缘并记录 停电后摇测 结果 ERR04"}]
        r = RM.evaluate_one(case, ctx, "①停电；②摇测电机绝缘（停电后摇测）ERR04")
        self.assertGreaterEqual(r["context_recall"], 0.99)
        self.assertGreaterEqual(r["faithfulness"], 0.99)

    def test_agent_detects_missing_hours(self):
        p = _payload(estimated_hours_and_level={})
        f = AM.validate_fields(p, {"query_metadata": {"fault_code": "ERR04"}}, _trace())
        self.assertFalse(f["estimated_hours_and_level"]["pass"])

    def test_nonstandard_code_not_flagged(self):
        p = _payload()
        p["fault_classification"]["fault_code"] = "NONE"
        f = AM.validate_fields(p, {"query_metadata": {"fault_code": "KM1"}}, _trace())
        self.assertTrue(f["fault_classification"]["pass"])

    def test_badcase_lifecycle(self):
        bc = {"status": "OPEN", "git_issue": {"state": "closed"}}
        bc = REG.transition(bc, "ANALYZING")
        bc = REG.transition(bc, "FIXING")
        bc = REG.record_fix(bc, description="errata", change_ref="FIX-001", layer="retrieval")
        bc = REG.record_retest(bc, {"pass": True}, {"pass": True})
        self.assertEqual(bc["status"], "CLOSED")
        self.assertIsNone(bc.get("close_blocked"))

    def test_badcase_reopen_on_failed_retest(self):
        bc = REG.record_retest({"status": "VERIFYING"}, {"pass": False})
        self.assertEqual(bc["status"], "REOPENED")

    def test_illegal_transition_rejected(self):
        out = REG.transition({"status": "OPEN"}, "CLOSED")
        self.assertIn("transition_error", out)

    def test_desensitize(self):
        text = ("张工手机 13812345678 邮箱 a@b.com 内网 192.168.1.20 "
                "工号:EMP123 设备 EQ-PORT-CRANE-03 故障码 ERR04")
        out, n = FW.desensitize(text)
        self.assertNotIn("13812345678", out)
        self.assertNotIn("a@b.com", out)
        self.assertNotIn("192.168.1.20", out)
        self.assertIn("EQ-PORT-CRANE-03", out)      # 设备编号必须保留
        self.assertIn("ERR04", out)                 # 故障码必须保留
        self.assertGreaterEqual(n, 3)

    def test_waterfall_and_breakpoint(self):
        spans = [{"span_id": "s1", "parent_span_id": None, "name": "retrieve",
                  "operation": "retrieval", "start_ms": 0, "end_ms": 5, "duration_ms": 5,
                  "status": "OK", "tokens_in": 0, "tokens_out": 0, "attributes": {}}]
        wf = TS.waterfall(spans)
        self.assertTrue(wf["interrupted"])
        self.assertIn("scada_query", wf["missing_required"])
        self.assertEqual(TS.locate_breakpoint(spans)["kind"], "TRACE_INTERRUPTED")

    def test_cost_metrics_sum_tokens(self):
        spans = [{"name": "llm_generate", "operation": "llm", "duration_ms": 100,
                  "status": "OK", "tokens_in": 10, "tokens_out": 20, "attributes": {}},
                 {"name": "reason", "operation": "llm", "duration_ms": 5, "status": "OK",
                  "tokens_in": 0, "tokens_out": 0, "attributes": {}}]
        c = TS.cost_metrics(spans)
        self.assertEqual(c["tokens_total"], 30)
        self.assertEqual(c["model_calls"], 1)       # 去重，不重复计模型调用


if __name__ == "__main__":
    unittest.main(verbosity=2)

