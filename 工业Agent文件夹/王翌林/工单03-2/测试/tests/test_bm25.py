# -*- coding: utf-8 -*-
"""任务2：BM25 倒排索引与工业短码精确检索。"""
from __future__ import annotations

from wo032.retrieval.bm25 import BM25Index, literal_list, tokenize


def _chunks():
    import json

    from wo032.common.config import CONFIG

    return [json.loads(line) for line in
            CONFIG.CHUNKS["anchor"].read_text(encoding="utf-8").splitlines() if line.strip()]


def test_tokenize_mixed_language():
    tokens = tokenize("变频器 ERR04 过流，检查 IGBT 模块")
    assert "ERR04" in tokens
    assert "变频" in tokens
    assert "IGBT" in tokens


def test_literal_list_compat():
    assert literal_list("['ERR04', 'OC']") == ["ERR04", "OC"]
    assert literal_list("SP-INV-IGBT-03") == ["SP-INV-IGBT-03"]
    assert literal_list("None") == []


def test_index_build_and_stats():
    index = BM25Index("anchor").build(_chunks())
    stats = index.stats()
    assert stats["documents"] == 203
    assert "ERR04" in stats["fault_code_index"]
    assert stats["spare_index_size"] > 0


def test_err04_exact_search():
    index = BM25Index("anchor", code_boost=2.5).build(_chunks())
    hits = index.search("变频器报 ERR04 过流", top_k=5, fault_codes=["ERR04"])
    assert hits
    assert any("ERR04" in (h.get("section", "") + h.get("text", "")) for h in hits[:3])


def test_component_code_search():
    index = BM25Index("anchor").build(_chunks())
    hits = index.search("KM1 接触器不吸合", top_k=5)
    assert hits
    assert any("KM1" in h.get("text", "") or "接触器" in h.get("text", "") for h in hits[:3])
