"""Trace 采集、查询、指标与告警测试（使用合成 JSONL，不依赖 04 大文件）。"""
import json

from trace_store import TraceStore


def _write(path, records):
    with open(path, "w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def _records():
    span = {"trace_id": "t1", "span_id": "s1", "parent_id": None, "name": "scada_query",
            "node": "tool", "start_ms": 1000, "end_ms": 1100, "duration_ms": 100,
            "status": "OK", "error": "", "attrs": {"status": "DEGRADED", "degraded": True},
            "ts": "2026-11-27T10:00:00"}
    llm = {"trace_id": "t1", "span_id": "s2", "parent_id": "s1", "name": "llm_generate",
           "node": "llm", "start_ms": 1100, "end_ms": 1200, "duration_ms": 100,
           "status": "OK", "error": "", "attrs": {"tokens_in": 10, "tokens_out": 5, "cost": 0.1},
           "ts": "2026-11-27T10:00:01"}
    cache = {"trace_id": "t1", "span_id": "s3", "parent_id": None, "name": "cache_lookup",
             "node": "cache", "start_ms": 900, "end_ms": 950, "duration_ms": 50,
             "status": "OK", "error": "", "attrs": {"hit": True}, "ts": "2026-11-27T10:00:00"}
    tail = {"trace_id": "t1", "name": "diagnosis", "kind": "trace", "start_ms": 900,
            "end_ms": 1300, "duration_ms": 400, "status": "BLOCKED",
            "attrs": {"device_no": "D1", "fault_code": "ERR04", "work_order_no": "W1",
                      "confidence": 0.3, "safety_blocked": True}}
    return [span, llm, cache, tail]


def test_trace_load_query_metrics_alerts(tmp_path):
    """加载、按设备/故障码/工单查询、监控指标与告警。"""
    path = _write(tmp_path / "trace-20261127.jsonl", _records())
    store = TraceStore([tmp_path]).load().finalize()
    assert len(store.traces) == 1
    trace = store.get("t1")
    assert trace["duration_ms"] == 400
    assert len(trace["spans"]) == 3
    assert len(store.list_traces(device_no="D1")) == 1
    assert len(store.list_traces(fault_code="ERR04")) == 1
    assert len(store.list_traces(work_order_no="W1")) == 1
    assert len(store.list_traces(trace_id="missing")) == 0
    metrics = store.metrics()
    assert metrics["traces"] == 1
    assert metrics["tokens_in"] == 10
    assert metrics["cache_hit_rate"] == 1.0
    types = {a["type"] for a in store.alerts()}
    assert {"TOOL_FAILURE", "LOW_CONFIDENCE", "SAFETY_FAILURE"} <= types
    assert path.exists()


def test_incremental_load_no_duplicate_spans(tmp_path):
    """同一文件重复扫描不应重复累计 span。"""
    _write(tmp_path / "trace-20261127.jsonl", _records())
    store = TraceStore([tmp_path]).load().finalize().load(force=True).finalize()
    assert len(store.get("t1")["spans"]) == 3


def test_incomplete_trace_alert(tmp_path):
    """缺少汇总行时应产生 Trace 中断告警。"""
    incomplete = _records()[:2]
    _write(tmp_path / "trace-20261128.jsonl", incomplete)
    store = TraceStore([tmp_path]).load().finalize()
    assert store.get("t1")["status"] == "INCOMPLETE"
    assert any(a["type"] == "TRACE_BROKEN" for a in store.alerts())
