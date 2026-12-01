# -*- coding: utf-8 -*-
"""任务5：知识图谱五元组、证据、去重与 Cypher 导出测试。"""
from __future__ import annotations

import json

from wo031.common.config import CONFIG
from wo031.graph.kg import KnowledgeGraph


def test_graph_build_and_validation(artifacts):
    graph = KnowledgeGraph()
    summary = graph.build()
    validation = graph.validate()
    assert summary["nodes"] > 100 and summary["edges"] > 100
    assert validation["issue_count"] == 0
    assert validation["duplicate_nodes"] == 0
    assert validation["five_tuple_coverage"] >= 0.9
    labels = summary["node_labels"]
    for required in ("Device", "Component", "FaultCode", "Cause", "Measure", "Spare",
                     "SafetyRule", "InspectionStandard"):
        assert labels.get(required, 0) > 0


def test_err04_five_tuple_query(artifacts):
    graph = KnowledgeGraph()
    graph.build()
    facts = graph.fault_facts("ERR04")
    assert facts["found"] is True
    assert facts["causes"] and facts["measures"] and facts["spares"]
    assert facts["safety"]
    assert any(s["part_no"] == "SP-INV-IGBT-03" for s in facts["spares"])
    assert all(item.get("evidence") for item in facts["causes"])
    assert all(item.get("evidence") for item in facts["measures"])


def test_component_and_spare_query(artifacts):
    graph = KnowledgeGraph()
    graph.build()
    by_component = graph.component_faults("接触器")
    assert by_component["faults"]
    usage = graph.spare_usage("SP-INV-IGBT-03")
    assert usage["usages"]


def test_cypher_export_has_merge_and_evidence(artifacts):
    cypher = (CONFIG.GRAPH_DIR / "graph.cypher").read_text(encoding="utf-8")
    assert "MERGE (n:" in cypher and "evidence" in cypher
    assert "MERGE (a)-[:" in cypher
    queries = (CONFIG.GRAPH_DIR / "queries.cypher").read_text(encoding="utf-8")
    assert queries.count("// ---- Q") == 6


def test_graph_json_saved(artifacts):
    data = json.loads((CONFIG.GRAPH_DIR / "graph.json").read_text(encoding="utf-8"))
    assert data["directed"] is True
    assert len(data["nodes"]) > 100
