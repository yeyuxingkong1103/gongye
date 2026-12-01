# -*- coding: utf-8 -*-
from pathlib import Path
from src.normalizer import normalize_query
from src.cache import QueryCache
from src.hybrid import HybridSearch
from rag.kb import load_docs
from rag.chunker import parent_child_chunks

ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "data" / "knowledge_base"


def test_normalize_slang():
    n = normalize_query("变频器报ERR04跳了咋整")
    assert "ERR04" in n["codes"]


def test_safety_intent():
    assert normalize_query("高压柜检修 LOTO 怎么做")["safety_intent"]


def test_cache_ttl_and_version():
    c = QueryCache(ttl_s=60, version="v1")
    c.put("q", 3, ["x"])
    assert c.get("q", 3) == ["x"]
    c.set_version("v2")
    assert c.get("q", 3) is None


def test_hybrid_hits_case():
    docs = load_docs(KB)
    chunks = []
    for d in docs:
        chunks += parent_child_chunks(d)
    hs = HybridSearch(chunks)
    recs = hs.search("门机报 ERR04 要换什么件", 3, rerank=True)
    assert any("案例" in str(r["meta"].get("section")) for r in recs)
