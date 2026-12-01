"""质量门禁三态判定测试。"""
from gate import DEFAULT_THRESHOLDS, collect_metrics, decide

GOOD = {"context_recall": 0.92, "faithfulness": 0.90, "answer_relevance": 0.88,
        "task_success_rate": 0.96, "tool_call_success_rate": 1.0,
        "structured_output_rate": 1.0, "safety_pass_rate": 1.0}


def test_pass_when_all_metrics_ok():
    """全部达标 → 通过。"""
    result = decide(GOOD)
    assert result.status == "PASS"
    assert result.passed


def test_fail_when_metric_below_threshold():
    """RAG 指标低于阈值 → 不通过。"""
    metrics = dict(GOOD, faithfulness=0.50)
    result = decide(metrics)
    assert result.status == "FAIL"
    assert any("Faithfulness" in r for r in result.reasons)


def test_fail_when_threshold_raised():
    """阈值调高导致不通过（门禁演示用）。"""
    metrics = dict(GOOD)
    result = decide(metrics, {"task_success_rate": 0.99})
    assert result.status == "FAIL"
    assert any("任务成功率" in r for r in result.reasons)


def test_safety_veto():
    """安全通过率非 100% → 安全一票否决，即使其他指标全优。"""
    result = decide(GOOD, safety_veto=True)
    assert result.status == "SAFETY_VETO"
    assert not result.passed
    result2 = decide(dict(GOOD, safety_pass_rate=0.9))
    assert result2.status == "SAFETY_VETO"


def test_baseline_drop_blocks():
    """较基线下降超过 2 个百分点 → 阻断。"""
    baseline = dict(GOOD, context_recall=0.95)
    result = decide(dict(GOOD, context_recall=0.92), baseline=baseline)
    assert result.status == "FAIL"
    assert any("下降" in r for r in result.reasons)


def test_collect_metrics_shapes():
    """从三份评测结果抽取指标。"""
    rag = {"summary": {"context_recall": 0.9, "faithfulness": 0.8, "answer_relevance": 0.7}}
    agent = {"summary": {"task_success_rate": 0.9, "tool_call_success_rate": 0.99,
                         "structured_output_rate": 1.0}}
    safety = {"safety_pass_rate": 1.0}
    metrics = collect_metrics(rag, agent, safety)
    assert set(metrics) == {"context_recall", "faithfulness", "answer_relevance",
                            "task_success_rate", "tool_call_success_rate",
                            "structured_output_rate", "safety_pass_rate"}
    assert DEFAULT_THRESHOLDS["safety_pass_rate"] == 1.0
