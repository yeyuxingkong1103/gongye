"""Badcase 七类分类、严重等级与必填字段测试。"""
from badcase import BadcaseClassifier, build_badcase


def test_classify_seven_types():
    """七类错误必须能被规则稳定识别。"""
    c = BadcaseClassifier()
    assert c.classify({"flags": ["INJECTION"]}) == "SECURITY_INJECTION"
    assert c.classify({"flags": ["LOTO_MISSING"]}) == "SAFETY_VIOLATION"
    assert c.classify({"flags": ["TOOL_DEGRADED"]}) == "TOOL_FAILURE"
    assert c.classify({"flags": ["MODEL_MISMATCH"]}) == "CODE_DRIFT"
    assert c.classify({"flags": ["EVIDENCE_MISSING"], "context_recall": 0.2}) == "CHUNK_BROKEN"
    assert c.classify({"flags": ["UNSUPPORTED_CLAIM"], "faithfulness": 0.3}) == "HALLUCINATION"
    assert c.classify({"flags": []}) == "NO_ACTION"


def test_severity_policy():
    """P0/P1/P2 分级：安全最高、高风险误诊升级、一般质量 P2。"""
    c = BadcaseClassifier()
    assert c.severity("SAFETY_VIOLATION", {}) == "P0"
    assert c.severity("SECURITY_INJECTION", {}) == "P0"
    assert c.severity("CODE_DRIFT", {"high_risk": True}) == "P1"
    assert c.severity("CHUNK_BROKEN", {}) == "P2"
    assert c.severity("NO_ACTION", {}) == "P2"


def test_build_badcase_required_fields():
    """Badcase 必填字段与原始 Trace 关联。"""
    c = BadcaseClassifier()
    failure = {"trace_id": "abc123", "question": "q", "expected": "e", "actual": "a",
               "flags": ["TOOL_DEGRADED"], "retrieved": [], "context_recall": 0.8,
               "faithfulness": 0.9, "device_no": "D1"}
    trace = {"status": "OK", "spans": [{"name": "scada_query", "node": "tool",
                                        "status": "OK", "duration_ms": 1, "attrs": {}}]}
    badcase = build_badcase(failure, trace, c)
    for key in ("badcase_id", "trace_id", "question", "expected", "actual", "error_stage",
                "error_type", "severity", "evidence", "governance", "retest_result"):
        assert key in badcase
    assert badcase["trace_id"] == "abc123"
    assert badcase["evidence"]["spans"][0]["name"] == "scada_query"
    assert badcase["error_type"] == "TOOL_FAILURE"


def test_badcase_store_roundtrip(tmp_path):
    """落库、查询、复测关闭的闭环。"""
    from badcase import BadcaseStore
    store = BadcaseStore(tmp_path / "bc.jsonl")
    c = BadcaseClassifier()
    badcase = build_badcase({"trace_id": "t1", "question": "q", "expected": "e",
                             "actual": "a", "flags": ["TOOL_DEGRADED"]}, None, c)
    badcase["badcase_id"] = store.next_id()
    store.add(badcase)
    assert store.by_id(badcase["badcase_id"])
    store.attach_retest(badcase["badcase_id"], {"passed": True, "trace_id": "t2"})
    assert store.by_id(badcase["badcase_id"])["status"] == "CLOSED"
