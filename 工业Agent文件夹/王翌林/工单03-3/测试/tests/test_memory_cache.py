# -*- coding: utf-8 -*-
"""三层记忆、TTL 治理、Prompt 压缩与两级缓存测试。"""
from __future__ import annotations

import numpy as np

from wo033.common.cache_router import CacheManager, PrefixCache, SemanticCache
from wo033.common.compress import PromptCompressor
from wo033.common.stores import DocumentStore, SQLMetadataStore, TTLStore
from wo033.memory.manager import MemoryManager
from wo033.memory.vector_store import MemoryVectorStore

LONG_TEXT = (
    "文档概述。ERR04 表示加速运行过电流，可能由 IGBT 模块异常或驱动电路失效导致。"
    "排查步骤与安全要求：停电、验电、放电、挂接地线、挂牌上锁；IGBT 温度 88℃ 超过阈值 75℃。"
    "来源：设备手册第1页。"
)


def _manager(tmp_path) -> MemoryManager:
    episodic = DocumentStore("", "test_db")
    episodic.collection_dir = tmp_path / "mongo"
    episodic.collection_dir.mkdir(parents=True, exist_ok=True)
    vectors = MemoryVectorStore(path=tmp_path / "v.npz")
    vectors.embedder = None
    vectors.records = []
    vectors.vectors = np.zeros((0, 1024), dtype=np.float32)
    vectors.records_path = tmp_path / "records.jsonl"
    vectors.dir = tmp_path
    vectors.meta_path = tmp_path / "meta.json"
    return MemoryManager(short=TTLStore("", "test:short"), episodic=episodic,
                         sql=SQLMetadataStore(), vectors=vectors)


def _episode_state(**extra):
    base = {"session_id": "M-S1", "device_id": "EQ-PORT-CRANE-03",
            "query": "ERR04 过温", "review": {"status": "APPROVED"}}
    base.update(extra)
    return base


def _diagnosis():
    return {"fault_classification": {
        "device_id": "EQ-PORT-CRANE-03", "fault_type": "变频器过温", "fault_code": "ERR04",
        "root_cause": [{"candidate": "IGBT 散热不良", "status": "待检测确认"}],
    }, "confidence_score": 0.66}


# ---------------- 记忆 ----------------
def test_short_term_memory_and_ttl(tmp_path):
    manager = _manager(tmp_path)
    manager.begin_session("M-S1", "EQ-PORT-CRANE-03", "ERR04 过温")
    manager.add_turn("M-S1", "user", "ERR04 过温")
    ctx = manager.get_short_context("M-S1")
    assert ctx["source_type"] == "MEMORY" and ctx["memory_tier"] == "short_term"
    assert ctx["data"]["messages"]

    manager.short.set("session:M-EXPIRED", {"messages": []}, ttl_s=0)
    assert manager.short.get("session:M-EXPIRED") is None
    assert manager.cleanup()["short_expired"] >= 0


def test_episodic_memory_dedup(tmp_path):
    manager = _manager(tmp_path)
    first = manager.record_episode(_episode_state(), _diagnosis(), approved=True)
    second = manager.record_episode(_episode_state(), _diagnosis(), approved=True)
    assert first["stored"] is True
    assert second["dedup"] is True and second["stored"] is False
    rows = manager.get_episodic_context("EQ-PORT-CRANE-03", "M-S1")
    assert rows and rows[0]["source_type"] == "MEMORY"


def test_long_term_requires_review(tmp_path):
    manager = _manager(tmp_path)
    skipped = manager.write_long_term(_episode_state(), _diagnosis(), approved=False)
    assert skipped["written"] == 0
    written = manager.write_long_term(_episode_state(), _diagnosis(), approved=True)
    assert written["written"] >= 1
    assert written["sql"] == "sqlite"


def test_memory_retrieve_marks_source_type(tmp_path):
    manager = _manager(tmp_path)
    manager.write_long_term(_episode_state(), _diagnosis(), approved=True)
    result = manager.retrieve("M-S1", "EQ-PORT-CRANE-03", "ERR04 过温", "ERR04", top_k=3)
    assert result["long_term"] and all(r["source_type"] == "MEMORY"
                                       for r in result["long_term"])
    assert result["memory_hits"]
    assert result["stats"]["policy"]["write_requires_review"] is True


def test_persistence_evidence_shape(tmp_path):
    manager = _manager(tmp_path)
    manager.write_long_term(_episode_state(), _diagnosis(), approved=True)
    evidence = manager.persistence_evidence()
    assert {"short_term_redis", "episodic_mongo", "long_term_vector",
            "long_term_sql"} <= set(evidence)


# ---------------- 压缩 ----------------
def test_compressor_preserves_critical_terms():
    result = PromptCompressor().compress(LONG_TEXT, 0.6)
    assert "ERR04" in result["preserved_terms"]
    assert "88℃" in result["preserved_terms"]
    assert result["term_preserved"] >= 2
    assert result["tokens_after"] <= result["tokens_before"]


def test_compressor_ratio_and_backend():
    result = PromptCompressor().compress(LONG_TEXT * 3, 0.5)
    assert 0 < result["ratio"] <= 1.0
    assert result["backend"]


# ---------------- 缓存 ----------------
def test_prefix_cache_hit():
    cache = PrefixCache()
    first = cache.get_or_build("系统提示+fewshot", lambda: {"text": "压缩前缀", "tokens": 100})
    second = cache.get_or_build("系统提示+fewshot", lambda: {"text": "压缩前缀", "tokens": 100})
    assert first["hit"] is False and second["hit"] is True
    assert cache.stats()["hits"] == 1 and cache.stats()["saved_tokens"] == 100


def test_semantic_cache_hit_and_miss():
    cache = SemanticCache(threshold=0.9, ttl_s=60)
    cache.set("ERR04 变频器过温", {"output": {"ok": True}}, namespace="diagnosis", tokens=500)
    hit = cache.get("ERR04 变频器过温", namespace="diagnosis")
    assert hit and hit["cache_hit"] is True
    assert cache.get("电机轴承异响", namespace="diagnosis") is None
    assert cache.stats()["backend"] in {"memory-ttl", "redis+memory"}


def test_semantic_cache_ttl_expiry():
    cache = SemanticCache(threshold=0.5, ttl_s=0)
    cache.set("ERR04 过温", {"output": {"ok": True}}, namespace="diagnosis")
    assert cache.get("ERR04 过温", namespace="diagnosis") is None


def test_cache_manager_saved_cost():
    manager = CacheManager()
    assert manager.estimate_saved_cost(1000) >= 0
    stats = manager.stats()
    assert {"prefix", "semantic"} <= set(stats)


def test_ttl_store_and_document_store(tmp_path):
    store = TTLStore("", "unit:ttl")
    store.set("k", {"v": 1}, ttl_s=30)
    assert store.get("k") == {"v": 1}
    assert store.ttl("k") <= 30
    store.set("expired", {"v": 2}, ttl_s=0)
    assert store.get("expired") is None

    # 使用临时集合目录，避免真实 data/store 中的历史文档造成重复运行时的误判
    doc = DocumentStore("", "unit_db")
    doc.collection_dir = tmp_path / "mongo"
    doc.collection_dir.mkdir(parents=True, exist_ok=True)
    assert doc.upsert_by_hash("c", {"content_hash": "h1", "v": 1})["dedup"] is False
    assert doc.upsert_by_hash("c", {"content_hash": "h1", "v": 1})["dedup"] is True
