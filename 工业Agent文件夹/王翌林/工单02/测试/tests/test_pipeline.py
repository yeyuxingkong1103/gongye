# -*- coding: utf-8 -*-
"""向量库 + 流水线集成测试（使用确定性哈希嵌入，不依赖 bge 下载）。"""
from mvp_rag.embedder import HashingEmbedder
from mvp_rag.generator import ExtractiveGenerator
from mvp_rag.pipeline import RAGPipeline
from mvp_rag.vector_store import QdrantStore, SearchHit


def _build_pipeline() -> RAGPipeline:
    embedder = HashingEmbedder()
    store = QdrantStore()
    store.ensure_collection(recreate=True)
    docs = [
        ("案例 04｜电机轴承温度过高", "轴承座温度超过80℃，检查润滑脂是否过量、联轴器是否对中。"),
        ("案例 11｜CPU 报 SF/ERR 红灯停机", "BF 红灯表示总线故障，检查 ET200 远程站供电。"),
        ("周点检表", "保护接地电阻应≤4Ω，每台设备用接地电阻测试仪测量。"),
    ]
    texts = [t for _, t in docs]
    vectors = embedder.encode(texts)
    payloads = [
        {"chunk_id": f"c{i}", "doc_id": d, "section": d, "text": t, "start": 0, "length": len(t)}
        for i, (d, t) in enumerate(docs)
    ]
    store.upsert(list(range(len(docs))), vectors, payloads)
    return RAGPipeline(embedder=embedder, store=store, generator=ExtractiveGenerator(), top_k=3)


def test_store_count_and_search():
    p = _build_pipeline()
    assert p.store.count() == 3
    hits = p.retrieve("轴承温度太高怎么办")
    assert len(hits) == 3
    assert hits[0].doc_id.startswith("案例 04")
    assert isinstance(hits[0], SearchHit)


def test_pipeline_query_returns_answer_and_metrics():
    p = _build_pipeline()
    result = p.query("电机轴承温度超过80℃怎么处理？")
    assert result.answer
    assert result.latency_ms >= 0
    assert len(result.hits) == 3
    assert "来源" in result.answer


def test_generative_fallback_without_hits():
    gen = ExtractiveGenerator()
    out = gen.generate("无关问题", [])
    assert "未检索到" in out.answer
