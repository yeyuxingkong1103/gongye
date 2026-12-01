# -*- coding: utf-8 -*-
"""任务4：向量库幂等写入、快照回滚与实体过滤测试。"""
from __future__ import annotations

from wo031.common.embedding import HashingEmbedder
from wo031.index.vector_store import VectorStore


def _chunk(cid: str, text: str, version: str = "v1", entity: str = "ERR04", level: str = "chunk"):
    return {"chunk_id": cid, "doc_id": "D1", "source": "x.md", "section": "s",
            "text": text, "strategy": "anchor", "level": level, "entity_id": entity,
            "memory_type": "long_term", "version": version, "page": 1}


def test_idempotent_upsert_and_versioning():
    store = VectorStore("unit", dim=1024)
    embedder = HashingEmbedder(1024)
    chunks = [_chunk("A", "变频器 ERR04 过流"), _chunk("B", "电机 轴承 温度")]
    first = store.build(chunks, embedder)
    assert first["added"] == 2 and store.count() == 2
    second = store.upsert(chunks, embedder)
    assert second["skipped"] == 2 and second["added"] == 0
    third = store.upsert([_chunk("A", "变频器 ERR04 过流 新版本", version="v2")], embedder)
    assert third["updated"] == 1 and store.count() == 2


def test_entity_filter_and_search():
    store = VectorStore("unit", dim=1024)
    embedder = HashingEmbedder(1024)
    store.build([_chunk("A", "变频器 ERR04 过流", entity="ERR04"),
                 _chunk("B", "电机 轴承 温度", entity="BEARING")], embedder)
    vector = embedder.encode_one("ERR04 过流", is_query=True)
    hits = store.search(vector, top_k=5, entity_id="ERR04")
    assert len(hits) == 1 and hits[0]["entity_id"] == "ERR04"
    assert hits[0]["memory_type"] == "long_term"


def test_snapshot_and_rollback(tmp_path, monkeypatch):
    from wo031.common.config import CONFIG

    monkeypatch.setattr(CONFIG, "SNAPSHOT_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(CONFIG, "BASE_DIR", tmp_path)
    store = VectorStore("unit", dim=1024)
    embedder = HashingEmbedder(1024)
    store.build([_chunk("A", "旧版本")], embedder)
    store.snapshot("t1")
    store.build([_chunk("A", "旧版本"), _chunk("B", "新增")], embedder)
    assert store.count() == 2
    rolled = VectorStore("unit", dim=1024).rollback(tmp_path / "snapshots" / "unit_t1")
    assert rolled.count() == 1
