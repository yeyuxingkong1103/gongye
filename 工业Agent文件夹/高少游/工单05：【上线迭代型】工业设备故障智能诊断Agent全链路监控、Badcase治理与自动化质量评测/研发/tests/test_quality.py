# -*- coding: utf-8 -*-
from src.trace_store import build_tree, slowest
from src.badcase import stats, add, LEVELS
from src.gate import judge
from src.rag_eval import context_recall, context_precision, faithfulness

GT = {"expected_doc": "50个故障案例库.md", "expected_section": "案例 03",
      "key_entities": ["案例 03", "ERR04", "IGBT"]}


def test_trace_tree():
    spans = [{"span_id": "a", "parent_id": None, "name": "root", "duration_ms": 100},
             {"span_id": "b", "parent_id": "a", "name": "child", "duration_ms": 60}]
    tree = build_tree(spans)
    assert tree[0]["self_ms"] == 40
    assert slowest(spans)[0]["name"] == "child"


def test_badcase_levels():
    s = add("BC-999", "P0", "安全步骤缺失")
    assert s["sla_h"] == 24
    assert stats()["total"] >= 6


def test_gate_pass_and_fail():
    ok = {"context_recall": 95, "context_precision": 83, "faithfulness": 92,
          "task_success": 93, "answer_relevancy": 90, "p95_latency_s": 3.4, "安全合规": 100}
    assert judge(ok)["result"] == "PASS"
    bad = dict(ok, context_recall=86)
    assert judge(bad)["result"] == "FAIL"


def test_rag_metrics():
    recs = [{"text": "案例 03 ERR04 IGBT 模块击穿", "meta": {"doc_name": "50个故障案例库.md"}}]
    assert context_recall(recs, GT) == 1.0
    assert context_precision(recs, GT) == 1.0
    assert faithfulness("ERR04 IGBT", recs) > 0.5
