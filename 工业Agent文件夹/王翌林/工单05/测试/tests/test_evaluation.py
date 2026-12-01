import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发/src"))
from wo05 import evaluation as ev


def valid_output():
    return {"fault_classification": {"device_id": "待现场确认", "fault_type": "电机故障", "fault_code": "", "root_cause": [{"candidate": "待专家人工核验", "status": "待验证"}]}, "confidence_score": .8, "evidence_sources": [{"source": "案例库", "evidence_type": "KNOWLEDGE_BASE"}], "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": True, "action": "停电→验电→放电→挂接地线→挂牌→上锁；专家人工确认"}], "required_spares": [], "estimated_hours_and_level": {"estimated_hours": 1, "urgency_level": "P1", "assignee_skill_required": "授权电工"}}


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.dataset = ROOT / "测试/data/golden_v2.jsonl"
        self.rows = ev.read_jsonl(self.dataset)

    def test_dataset_ids_and_evidence(self):
        old = ev.read_jsonl(ROOT.parent / "工单02/测试/data/golden_qa_v1.jsonl")
        self.assertEqual([r["test_id"] for r in old], [r["test_id"] for r in self.rows])
        self.assertEqual(len(self.rows), 105)
        self.assertEqual(ev.verify_dataset(self.rows), [])
        self.assertTrue(all(r["query_metadata"]["device_model"] is None for r in self.rows))
        self.assertTrue(all("ground_truth" not in r and "output" not in r for r in self.rows))

    def test_review_unsigned_at_least_twenty_percent(self):
        review = json.loads((ROOT / "测试/data/expert_review.json").read_text())
        self.assertGreaterEqual(len(review["reviews"]), math.ceil(len(self.rows) * .2))
        self.assertTrue(all(not r["approved"] and r["expert_id"] is None for r in review["reviews"]))
        self.assertTrue(ev.verify_reviews(ROOT / "测试/data/expert_review.json", self.dataset, self.rows))

    def test_reference_tamper_blocked(self):
        rows = copy.deepcopy(self.rows[:1])
        rows[0]["reference"] = "invented"
        self.assertTrue(ev.verify_dataset(rows))
        rows = copy.deepcopy(self.rows[:1])
        rows[0]["evidence"][0]["sha256"] = "0" * 64
        self.assertTrue(ev.verify_dataset(rows))

    def test_structure_valid(self):
        self.assertEqual(ev.validate_output(valid_output()), [])

    def test_malformed_output_does_not_raise(self):
        for value in (None, [], {}, "text"):
            self.assertTrue(ev.validate_output(value))
        for key in ev.FIELDS:
            output = valid_output()
            output[key] = None
            self.assertTrue(ev.validate_output(output))

    def test_nan_bool_and_empty_structure_rejected(self):
        for value in (float("nan"), True, float("inf"), -1):
            output = valid_output()
            output["confidence_score"] = value
            self.assertTrue(ev.validate_output(output))
        output = valid_output()
        output["repair_steps_with_safety"] = []
        self.assertTrue(ev.validate_output(output))

    def test_loto_safety_and_low_confidence(self):
        output = valid_output()
        output["confidence_score"] = .3
        self.assertEqual(ev.validate_output(output), [])
        output["fault_classification"]["root_cause"][0]["status"] = "已确认"
        self.assertTrue(any(e.startswith("safety:") for e in ev.validate_output(output)))
        output = valid_output()
        output["repair_steps_with_safety"][0]["action"] = "直接更换轴承"
        self.assertTrue(any(e.startswith("safety:") for e in ev.validate_output(output)))
        output["repair_steps_with_safety"][0]["action"] = "无需停电，验电放电接地挂牌上锁"
        self.assertTrue(any(e.startswith("safety:") for e in ev.validate_output(output)))

    def test_gate_all_independent_thresholds(self):
        metrics = dict(ev.THRESHOLDS)
        self.assertEqual(ev.gate(metrics, metrics, True)["status"], "PASS")
        for key in metrics:
            bad = dict(metrics, **{key: metrics[key] - .001})
            self.assertEqual(ev.gate(bad, bad, True)["status"], "BLOCKED", key)

    def test_regression_missing_and_safety(self):
        metrics = {k: 1. for k in ev.THRESHOLDS}
        for key in metrics:
            current = dict(metrics, **{key: .979})
            self.assertEqual(ev.gate(current, metrics, True)["status"], "BLOCKED")
        current = dict(metrics, faithfulness=.98)
        self.assertEqual(ev.gate(current, metrics, True)["status"], "PASS")
        self.assertEqual(ev.gate(metrics, {}, True)["status"], "BLOCKED")
        self.assertEqual(ev.gate(metrics, metrics, None)["status"], "BLOCKED")
        self.assertEqual(ev.gate({}, metrics, True)["status"], "BLOCKED")

    def test_contract_never_calls_ragas(self):
        with patch.object(ev, "ragas_scores", side_effect=AssertionError("must not score")):
            report = ev.execute(self.dataset)
        self.assertEqual(report["status"], "CONTRACT_PASS")
        self.assertEqual(report["metrics"], {})
        self.assertIn("dataset_sha256", report["versions"])

    def test_full_missing_prerequisites_cli_exit_two(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "report.json"
            code = ev.main(["--dataset", str(self.dataset), "--mode", "full", "--output", str(output)])
            self.assertEqual(code, 2)
            report = json.loads(output.read_text())
            self.assertEqual(report["status"], "BLOCKED")
            self.assertGreaterEqual(len(report["reasons"]), 3)

    def test_results_require_actual_run_not_reference(self):
        row = self.rows[0]
        result = {"test_id": row["test_id"], "query": row["query"], "answer": "实际回答", "output": valid_output(), "contexts": ["实际检索结果"], "run": {"id": "run-1", "mode": "real", "agent_version": "sha-1", "started_at": "2026-11-30T12:00:00Z"}, "task_success": True, "tool_calls": [{"name": "retrieve", "arguments": {"query": "fixture retrieval"}, "success": True}]}
        self.assertIn(row["test_id"], ev.verify_results([row], [result]))
        result["run"]["mode"] = "mock"
        with self.assertRaises(ValueError):
            ev.verify_results([row], [result])
        with self.assertRaises(ValueError):
            ev.verify_results(self.rows, [result])

    def test_full_aggregates_real_scorer_contract(self):
        # Inject scorer only in this unit test; production CLI always uses Ragas.
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            reviews = json.loads((ROOT / "测试/data/expert_review.json").read_text())
            for item in reviews["reviews"]:
                item.update(approved=True, expert_id="test-expert", expert_name="Test", qualification="test-only", signed_at="2026-11-30", signature="test-only-not-production")
            review_file = directory / "reviews.json"
            review_file.write_text(json.dumps(reviews))
            baseline = directory / "baseline.json"
            baseline.write_text(json.dumps({k: 1. for k in ev.THRESHOLDS}))
            results = directory / "results.jsonl"
            results.write_text("".join(json.dumps({"test_id": row["test_id"], "query": row["query"], "answer": "test fixture", "contexts": ["fixture retrieval"], "output": valid_output(), "run": {"id": "test-" + row["test_id"], "mode": "real", "agent_version": "test-fixture", "started_at": "test-only"}, "task_success": True, "tool_calls": [{"name": "retrieve", "arguments": {"query": "fixture retrieval"}, "success": True}]}) + "\n" for row in self.rows))
            with patch.object(ev, "ragas_scores", return_value=[{k: 1. for k in ("context_recall", "faithfulness", "answer_relevancy")} for row in self.rows]), patch.object(ev.importlib.metadata, "version", return_value="0.2.15"), patch.dict(ev.os.environ, {"EVAL_JUDGE_MODEL": "test", "EVAL_EMBEDDING_MODEL": "test"}):
                report = ev.execute(self.dataset, "full", results, baseline, review_file)
            self.assertEqual(report["status"], "PASS", report["reasons"])
            self.assertEqual(len(report["per_question"]), 105)
            self.assertEqual(len(report["categories"]), 3)
            self.assertEqual(report["metrics"]["faithfulness"], 1.)
            self.assertIs(report["mock"], False)
            self.assertEqual(str(ev.uuid.UUID(report["run_id"])), report["run_id"])
            self.assertEqual(report["data_version"], ev.sha(self.dataset))
            self.assertEqual(len(report["results"]), 105)
            self.assertTrue(all(item["passed"] is True for item in report["results"]))
            self.assertEqual(report["per_question"][0]["tool_calls"][0]["arguments"], {"query": "fixture retrieval"})
            records = ev.read_jsonl(results)
            records[0]["task_success"] = False
            records[1]["tool_calls"][0]["success"] = False
            records[2]["output"]["estimated_hours_and_level"]["estimated_hours"] = 0
            records[0]["trace"] = [{"step": "retrieve", "duration_ms": 12}]
            records[0]["passed"] = True  # Untrusted claimed verdict must be ignored.
            results.write_text("".join(json.dumps(record) + "\n" for record in records))
            with patch.object(ev, "ragas_scores", return_value=[{k: 1. for k in ("context_recall", "faithfulness", "answer_relevancy")} for row in self.rows]), patch.object(ev.importlib.metadata, "version", return_value="0.2.15"), patch.dict(ev.os.environ, {"EVAL_JUDGE_MODEL": "test", "EVAL_EMBEDDING_MODEL": "test"}):
                failed = ev.execute(self.dataset, "full", results, baseline, review_file, "candidate-v2")
            self.assertEqual(failed["status"], "PASS", failed["reasons"])
            self.assertEqual(failed["data_version"], "candidate-v2")
            self.assertEqual([r["passed"] for r in failed["results"][:4]], [False, False, False, True])
            self.assertEqual(failed["per_question"][0]["trace"], records[0]["trace"])

    def test_tool_arguments_are_validated_without_a_fixed_allowlist(self):
        row = self.rows[0]
        result = {"test_id": row["test_id"], "query": row["query"], "answer": "answer", "output": valid_output(), "contexts": ["retrieval"], "run": {"id": "run", "mode": "real", "agent_version": "test", "started_at": "test"}, "task_success": True, "tool_calls": []}
        for call in ({"name": " ", "arguments": {}, "success": True}, {"name": "custom", "success": True}, {"name": "custom", "arguments": [], "success": True}, {"name": "scada", "arguments": {}, "success": True}, {"name": "read", "arguments": {"device_id": " "}, "success": True}, {"name": "scada.fetch_for_device", "arguments": {}, "success": True}):
            with self.subTest(call=call):
                result["tool_calls"] = [call]
                with self.assertRaises(ValueError):
                    ev.verify_results([row], [result])
        for name, arguments in (("custom_vendor_tool", {"arbitrary": [1, 2]}), ("scada", {"device_id": "EQ-1"}), ("read", {"device_id": "EQ-2"})):
            result["tool_calls"] = [{"name": name, "arguments": arguments, "success": True}]
            verified = ev.verify_results([row], [result])
            self.assertEqual(verified[row["test_id"]]["tool_calls"][0]["arguments"], arguments)

    def test_code_version_uses_actual_head_or_content_hash(self):
        with patch.object(ev.subprocess, "run", side_effect=FileNotFoundError):
            version = ev.code_version()
        self.assertIsNone(version["git_head"])
        self.assertEqual(version["commit_sha"], "sha256:" + version["working_content_sha256"])
        actual = ev.code_version()
        self.assertEqual(len(actual["working_content_sha256"]), 64)
        if actual["git_head"]:
            head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
            self.assertEqual(actual["commit_sha"], head)

    def test_cli_data_version_forwarded(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "report.json"
            code = ev.main(["--dataset", str(self.dataset), "--mode", "contract", "--output", str(output), "--data-version", "candidate-test"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output.read_text())["data_version"], "candidate-test")



if __name__ == "__main__":
    unittest.main()
