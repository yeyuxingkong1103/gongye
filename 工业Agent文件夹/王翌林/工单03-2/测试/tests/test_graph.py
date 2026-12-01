# -*- coding: utf-8 -*-
"""任务4：图谱五元组推理与检索融合。"""
from __future__ import annotations

from wo032.retrieval.graph_enhance import GraphEnhancer, _phrases


def test_err04_five_tuple():
    enhancer = GraphEnhancer()
    facts = enhancer.facts_for_query({"fault_codes": ["ERR04"]})
    assert facts["found"] is True
    block = facts["facts"][0]
    assert block["causes"] and block["measures"] and block["spares"]
    assert block["safety"]
    assert block["paths"]


def test_component_maps_to_fault():
    enhancer = GraphEnhancer()
    facts = enhancer.facts_for_query({"components": ["IGBT"]})
    assert facts["found"] is True


def test_unknown_component_returns_empty():
    enhancer = GraphEnhancer()
    facts = enhancer.facts_for_query({"components": ["不存在的部件XYZ"]})
    assert facts["found"] is False


def test_boost_keeps_evidence_and_sources():
    enhancer = GraphEnhancer()
    hits = [
        {"chunk_id": "a", "text": "更换 IGBT 模块并检查驱动板 停电验电挂牌上锁", "section": "s1"},
        {"chunk_id": "b", "text": "年度保养计划", "section": "s2"},
    ]
    result = enhancer.boost(hits, {"fault_codes": ["ERR04"]}, weight=0.15)
    assert result["applied"] is True
    assert result["facts"]["facts"][0]["causes"]
    assert result["hits"][0]["chunk_id"] == "a"
    assert result["hits"][0]["graph_bonus"] > 0
    assert "graph_terms" in result["hits"][0]


def test_phrase_split():
    phrases = _phrases("IGBT 模块异常或驱动电路失效；检查散热")
    assert any("IGBT" in p for p in phrases)
