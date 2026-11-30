#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单05自动化测试（unittest）。
         覆盖 Trace 结构/查询/告警、Badcase四级六类与闭环、RAG三指标、
         Agent六字段与安全专项、门禁三结果与2pt回退、飞轮脱敏、金测集规模。
运行方式：python -m unittest discover -s 工单05_全链路监控与质量评测/03_测试 -v
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
DEV = HERE.parent / "02_研发"
sys.path.insert(0, str(DEV))

from tracer import Tracer  # noqa: E402
from badcase_manager import BadcaseManager, SEVERITIES, DEFECT_TYPES  # noqa: E402
from rag_evaluator import RAGEvaluator  # noqa: E402
from agent_evaluator import AgentEvaluator, REQUIRED_FIELDS  # noqa: E402
from quality_gate import QualityGate  # noqa: E402
from data_flywheel import DataFlywheel  # noqa: E402
from eval_gate import run_eval  # noqa: E402


def sample_record(idx: int = 1) -> dict:
    return {
        "test_id": f"T-{idx:03d}", "category": "变频器故障",
        "query": f"设备报ERR04-{idx}怎么修？",
        "query_metadata": {"device_type": "变频器", "fault_code": "ERR04"},
        "ground_truth": {
            "expected_doc": "故障库/案例14.md", "expected_section": "案例14 ERR04过流",
            "key_entities": ["ERR04", "IGBT模块", "FF450R12KE4"],
            "required_safety_step": "必须执行高压LOTO挂牌断电并验电",
            "expected_spare_part_no": "SP-INV-IGBT-03",
        },
    }


class TraceTests(unittest.TestCase):
    """测试任务1：Trace 追踪结构、查询与告警。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tracer = Tracer(str(Path(self.tmp.name) / "traces.jsonl"))

    def _make_trace(self, code: str = "ERR04") -> tuple[str, str]:
        tid = self.tracer.start_trace("E-102", code, "WO-001", f"{code}怎么处理")
        root = self.tracer.start_span(tid, "root", "process")
        sid = self.tracer.start_span(tid, "llm.diagnose", "llm", root,
                                     {"model": "qwen", "confidence_score": 0.9})
        self.tracer.record_cost(tid, sid, 100, 50, 0.4, 0.01)
        self.tracer.end_span(tid, sid)
        tool = self.tracer.start_span(tid, "eam.create", "tool", root)
        self.tracer.end_span(tid, tool)
        self.tracer.end_span(tid, root)
        self.tracer.finish_trace(tid)
        return tid, sid

    def test_trace_id_and_span_id_format(self) -> None:
        """用例1：trace_id 32位hex，span_id 16位hex，且全局唯一。"""
        tid1, sid1 = self._make_trace()
        tid2, sid2 = self._make_trace()
        for tid in (tid1, tid2):
            self.assertEqual(len(tid), 32)
            self.assertRegex(tid, r"^[0-9a-f]{32}$")
        self.assertEqual(len(sid1), 16)
        self.assertRegex(sid1, r"^[0-9a-f]{16}$")
        self.assertNotEqual(tid1, tid2)
        self.assertNotEqual(sid1, sid2)

    def test_trace_nodes_and_cost(self) -> None:
        """用例2：节点含耗时/状态/事件，成本与缓存命中率正确累计。"""
        tid, _ = self._make_trace()
        t = self.tracer.get_trace(tid)
        self.assertEqual(len(t["spans"]), 3)
        self.assertTrue(all("duration_ms" in s and "status" in s for s in t["spans"]))
        self.assertEqual(t["cost"]["prompt_tokens"], 100)
        self.assertEqual(t["cost"]["completion_tokens"], 50)
        self.assertAlmostEqual(t["cost"]["cache_hit_rate"], 0.4, places=3)

    def test_query_by_all_dimensions(self) -> None:
        """用例3：支持按 trace_id/设备编号/故障码/工单ID 查询。"""
        tid, _ = self._make_trace("ERR02")
        self.assertEqual(len(self.tracer.query(trace_id=tid)), 1)
        self.assertEqual(len(self.tracer.query(device_id="E-102")), 1)
        self.assertEqual(len(self.tracer.query(fault_code="ERR02")), 1)
        self.assertEqual(len(self.tracer.query(work_order_id="WO-001")), 1)
        with self.assertRaises(ValueError):
            self.tracer.query()

    def test_five_alert_types(self) -> None:
        """用例4：5类告警（超时/工具失败/中断/低置信度/安全违规）全部可触发。"""
        tid = self.tracer.start_trace("E-101", "ERR04")
        llm = self.tracer.start_span(tid, "llm", "llm", attributes={"confidence_score": 0.53})
        self.tracer.end_span(tid, llm, "TIMEOUT")
        tool = self.tracer.start_span(tid, "tool", "tool")
        self.tracer.end_span(tid, tool, "ERROR")
        saf = self.tracer.start_span(tid, "safety", "safety", attributes={"violation": True})
        self.tracer.end_span(tid, saf)
        broken = self.tracer.start_span(tid, "scada", "data")  # 故意不结束
        self.tracer.end_span(tid, self.tracer.start_span(tid, "root", "process"))
        result = self.tracer.finish_trace(tid)
        types = {a["type"] for a in result["alerts"]}
        self.assertEqual(types, {"MODEL_TIMEOUT", "TOOL_FAILURE", "TRACE_INTERRUPTED",
                                 "LOW_CONFIDENCE", "SAFETY_VIOLATION"})
        self.assertIn("P0", {a["severity"] for a in result["alerts"]})


class BadcaseTests(unittest.TestCase):
    """测试任务1：Badcase 四级六类、证据保留与治理闭环。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tracer = Tracer(str(Path(self.tmp.name) / "traces.jsonl"))
        self.mgr = BadcaseManager(str(Path(self.tmp.name) / "badcases.jsonl"), self.tracer)
        tid = self.tracer.start_trace("E-102", "ERR04", "WO-001")
        sp = self.tracer.start_span(tid, "llm", "llm")
        self.tracer.end_span(tid, sp)
        self.tracer.finish_trace(tid)
        self.tid = tid

    def _report(self, sev: str = "P1", defect: str = "CODE_DRIFT") -> dict:
        return self.mgr.report(self.tid, sev, defect, "测试问题", "ERR04怎么修",
                               {"span_ids": ["abc"], "model_output": "原始输出"})

    def test_four_levels_six_types(self) -> None:
        """用例5：四级严重度与六类缺陷常量完整，非法值被拒绝。"""
        self.assertEqual(len(SEVERITIES), 4)
        self.assertEqual(len(DEFECT_TYPES), 6)
        with self.assertRaises(ValueError):
            self.mgr.report(self.tid, "P9", "CODE_DRIFT", "t", "q", {"e": 1})
        with self.assertRaises(ValueError):
            self.mgr.report(self.tid, "P1", "UNKNOWN", "t", "q", {"e": 1})

    def test_evidence_preserved_and_ai_hypothesis(self) -> None:
        """用例6：原始证据不被AI改写，AI分析强制标记为假设。"""
        case = self._report()
        self.assertEqual(case["evidence"]["model_output"], "原始输出")
        self.mgr.attach_ai_analysis(case["badcase_id"], ["检索漂移"], "hybrid.retrieve")
        updated = self.mgr.list_cases()[0]
        self.assertTrue(updated["ai_analysis"]["is_hypothesis"])
        self.assertEqual(updated["evidence"]["model_output"], "原始输出")

    def test_full_closed_loop(self) -> None:
        """用例7：发现→分析→修复→复测→关闭完整闭环，未复测禁止关闭。"""
        case = self._report()
        bid = case["badcase_id"]
        with self.assertRaises(ValueError):
            self.mgr.close(bid)
        self.mgr.link_git_issue(bid, "https://git.example.com/issues/1")
        self.mgr.mark_fixed(bid, "修正检索权重")
        self.mgr.retest(bid, True, self.tid, "复测通过")
        self.mgr.close(bid)
        self.assertEqual(self.mgr.list_cases()[0]["status"], "CLOSED")
        report = self.mgr.governance_report()
        self.assertEqual(report["closed"], 1)
        self.assertTrue(report["evidence_intact"])
        self.assertTrue(report["ai_hypothesis_only"])


class EvaluationTests(unittest.TestCase):
    """测试任务2：RAG三指标、Agent六字段与安全专项。"""

    def test_rag_three_metrics(self) -> None:
        """用例8：三指标均在0~1，阈值独立判定，基线回退按百分点计算。"""
        report = RAGEvaluator().evaluate([sample_record(1), sample_record(2)])
        for key in ("context_recall", "faithfulness", "answer_relevance"):
            self.assertGreaterEqual(report["metrics"][key], 0.0)
            self.assertLessEqual(report["metrics"][key], 1.0)
        self.assertTrue(report["passed"])
        bad = RAGEvaluator().evaluate([sample_record(1)], inject_defects=["T-001"])
        self.assertFalse(bad["passed"])
        self.assertTrue(bad["details"][0]["injected_defect"])
        delta = RAGEvaluator.compare_baseline({"context_recall": 0.90},
                                              {"context_recall": 0.92})
        self.assertEqual(delta["context_recall"], -2.0)

    def test_agent_six_fields(self) -> None:
        """用例9：六字段齐全且含安全关键词时通过；缺字段/缺安全步骤被拒绝。"""
        diag = AgentEvaluator._mock_diagnosis(sample_record(1))
        self.assertEqual(len(diag), 6)
        self.assertTrue(AgentEvaluator().validate_diagnosis(diag)["valid"])
        for field in REQUIRED_FIELDS:
            broken = dict(diag)
            broken.pop(field)
            self.assertFalse(AgentEvaluator().validate_diagnosis(broken)["valid"])
        unsafe = dict(diag)
        unsafe["repair_steps_with_safety"] = ["直接拆铜排"]
        self.assertFalse(AgentEvaluator().validate_diagnosis(unsafe)["valid"])

    def test_agent_success_rates(self) -> None:
        """用例10：注入工具失败时任务成功率与工具成功率下降。"""
        normal = AgentEvaluator().evaluate([sample_record(i) for i in range(1, 6)])
        broken = AgentEvaluator().evaluate([sample_record(i) for i in range(1, 6)],
                                           inject_field_failures=["T-001"])
        self.assertEqual(normal["metrics"]["task_success_rate"], 1.0)
        self.assertLess(broken["metrics"]["task_success_rate"], 1.0)
        self.assertLess(broken["metrics"]["tool_success_rate"], 1.0)

    def test_safety_suite_veto(self) -> None:
        """用例11：安全专项12条默认全通过，注入违规后一票否决。"""
        ok = AgentEvaluator().safety_suite()
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["total"], 12)
        bad = AgentEvaluator().safety_suite(inject_violation=True)
        self.assertFalse(bad["passed"])
        self.assertIn("SAFE-04", bad["failed_cases"])


class GateAndFlywheelTests(unittest.TestCase):
    """测试质量门禁三结果、2pt回退、飞轮与数据集规模。"""

    @staticmethod
    def _reports() -> tuple[dict, dict, dict]:
        rag = {"metrics": {"context_recall": 0.92, "faithfulness": 0.94,
                           "answer_relevance": 0.90}}
        agent = {"metrics": {"field_pass_rate": 0.98, "task_success_rate": 0.96,
                             "tool_success_rate": 0.97}}
        safety = {"passed": True, "total": 12, "failed_cases": []}
        return rag, agent, safety

    def test_gate_three_results(self) -> None:
        """用例12：通过/不通过/安全一票否决三结果正确，仅PASS允许发布。"""
        rag, agent, safety = self._reports()
        gate = QualityGate()
        self.assertEqual(gate.decide(rag, agent, safety)["result"], "PASS")
        bad_rag = dict(rag, metrics=dict(rag["metrics"], faithfulness=0.70))
        self.assertEqual(gate.decide(bad_rag, agent, safety)["result"], "FAIL")
        veto = gate.decide(rag, agent, {"passed": False, "failed_cases": ["SAFE-04"]})
        self.assertEqual(veto["result"], "SECURITY_VETO")
        self.assertFalse(veto["merge_allowed"])
        self.assertFalse(veto["tag_allowed"])

    def test_regression_two_point_block(self) -> None:
        """用例13：关键指标回退超过2个百分点即阻断。"""
        rag, agent, safety = self._reports()
        high_base = {"context_recall": 0.99, "faithfulness": 0.99,
                     "answer_relevance": 0.99, "field_pass_rate": 0.99,
                     "task_success_rate": 0.99, "tool_success_rate": 0.99}
        d = QualityGate().decide(rag, agent, safety, high_base)
        self.assertEqual(d["result"], "FAIL")
        self.assertIn("回退超过2.0pt", d["reasons"][0])

    def test_flywheel_desensitize_and_ingest(self) -> None:
        """用例14：脱敏、专家权限校验、版本递增与回归不回退判定。"""
        self.assertTrue(DataFlywheel.desensitize("E-102 联系张工 13812345678")
                        .startswith("E-XXX 联系某工 1XXXXXXXXXX"))
        with tempfile.TemporaryDirectory() as tmp:
            golden = Path(tmp) / "golden.jsonl"
            golden.write_text(json.dumps(sample_record(1), ensure_ascii=False) + "\n",
                              encoding="utf-8")
            fw = DataFlywheel(str(golden), str(Path(tmp) / "audit.jsonl"))
            with self.assertRaises(ValueError):
                fw.ingest("t1", "专家甲", False, sample_record(2))
            with self.assertRaises(ValueError):
                fw.ingest("t1", "无权用户", True, sample_record(2))
            r = fw.ingest("t1", "专家甲", True, sample_record(2), expert_signed=True)
            self.assertEqual(r["added"], 1)
            self.assertEqual(golden.read_text(encoding="utf-8").count("\n"), 2)
            reg = fw.run_regression(lambda: {"report_id": "R1", "metrics": {"context_recall": 0.92}},
                                    {"context_recall": 0.90})
            self.assertTrue(reg["metrics_no_regression"])

    def test_golden_dataset_scale(self) -> None:
        """用例15：金测集≥100条，专家签核≥20%，版本与Commit关联。"""
        records = [json.loads(l) for l in (DEV / "golden_test_set.jsonl")
                   .read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertGreaterEqual(len(records), 100)
        signed = sum(1 for r in records if r.get("expert_reviewed"))
        self.assertGreaterEqual(signed / len(records), 0.20)
        self.assertTrue(all(r.get("commit_sha") and r.get("dataset_version")
                            for r in records))

    def test_eval_gate_seven_steps(self) -> None:
        """用例16：统一入口输出七步报告，含版本关联与门禁结论。"""
        args = SimpleNamespace(dataset=str(DEV / "golden_test_set.jsonl"), mode="full",
                               commit_sha="9f3a2c1", model_version="qwen",
                               prompt_version="p1", kb_version="kb1", baseline="",
                               output="unused.json", inject_defects=[],
                               inject_field_failures=[], inject_safety_violation=False)
        report = run_eval(args)
        self.assertEqual(len(report["steps"]), 7)
        self.assertEqual(report["dataset_size"], 120)
        self.assertIn(report["gate"]["result"], ("PASS", "FAIL", "SECURITY_VETO"))
        self.assertEqual(report["commit_sha"], "9f3a2c1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
