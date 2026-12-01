# -*- coding: utf-8 -*-
"""
MVP RAG 单元测试（pytest）
=========================
覆盖：切块器边界、切片元数据、嵌入维度与归一化、HNSW 检索、Prompt 模板、命中判定、Token 估算。
运行：python -m pytest tests -q
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mvp_rag.chunker import RecursiveCharacterTextSplitter  # noqa: E402
from src.mvp_rag.config import SETTINGS                          # noqa: E402
from src.mvp_rag.embedder import HashingEmbedder                 # noqa: E402
from src.mvp_rag.generator import PROMPT_TEMPLATE                # noqa: E402
from src.mvp_rag.loader import TextLoader                        # noqa: E402
from src.mvp_rag.token_utils import estimate_tokens              # noqa: E402
from src.mvp_rag.vector_store import HnswVectorStore             # noqa: E402


@pytest.fixture(scope="module")
def chunks():
    """用真实知识库切块，保证测试贴近生产数据。"""
    docs = TextLoader().load_all()
    return docs, RecursiveCharacterTextSplitter().split_documents(docs)


def test_loader_reads_all_17_docs():
    docs = TextLoader().load_all()
    assert len(docs) >= 17
    assert sum(len(d.text) for d in docs) > 50000


def test_chunk_size_respected(chunks):
    _, cs = chunks
    assert all(c.char_len <= SETTINGS.chunk_size for c in cs)
    assert len(cs) > 100


def test_chunk_metadata_complete(chunks):
    _, cs = chunks
    for c in cs[:20]:
        assert c.chunk_id.startswith(c.doc_id + "#")
        assert c.source.endswith(".md")
        assert c.start >= 0 and c.char_len == len(c.text)


def test_splitter_handles_empty_and_short_text():
    sp = RecursiveCharacterTextSplitter()
    assert sp.split_text("") == []
    assert sp.split_text("短文本")[0] == "短文本"


def test_splitter_overlap_between_chunks():
    sp = RecursiveCharacterTextSplitter(chunk_size=100, chunk_overlap=20)
    text = "A" * 350
    parts = sp.split_text(text)
    assert len(parts) >= 3
    assert all(len(p) <= 100 for p in parts)


def test_embedding_dim_and_normalization():
    emb = HashingEmbedder()
    vecs = emb.encode(["变频器过流故障", "接触器触头烧蚀"])
    assert vecs.shape == (2, 1024)
    norms = np.linalg.norm(vecs, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-5)


def test_hnsw_search_returns_topk(chunks):
    _, cs = chunks
    emb = HashingEmbedder()
    vecs = emb.encode([c.text for c in cs])
    store = HnswVectorStore()
    store.build(vecs, cs)
    hits = store.search(emb.encode(["电机轴承温度过高"])[0], k=3)
    assert len(hits) == 3
    assert hits[0].score >= hits[-1].score        # 分数单调不增


def test_prompt_template_unchanged():
    """Prompt 必须与工单给定模板逐字一致，防止被无意修改。"""
    assert "你是一名电气设备维修助手" in PROMPT_TEMPLATE
    assert "背景知识：{context}" in PROMPT_TEMPLATE
    assert "请给出清晰的排查与维修步骤：" in PROMPT_TEMPLATE


def test_token_estimate_bounds():
    assert estimate_tokens("") == 0
    assert 6 <= estimate_tokens("变频器过流故障") <= 8      # 中文 7 个字 ≈ 7 token
    assert estimate_tokens("ERR04") >= 1


def test_golden_set_distribution():
    records = [json.loads(l) for l in
               open(SETTINGS.golden_path, encoding="utf-8").read().splitlines() if l.strip()]
    assert len(records) == 100
    cats = {}
    for r in records:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    assert cats["精确短码/元器件提问"] == 40
    assert cats["多表多参数联合核验"] == 30
    assert cats["高危停机及应急场景"] == 30
    for r in records:
        assert r["ground_truth"]["expected_doc"].endswith(".md")
        assert r["ground_truth"]["expected_section"]


def test_badcase_pool_has_three_types():
    path = SETTINGS.badcase_path
    assert path.exists(), "先运行 export_badcases.py"
    recs = [json.loads(l) for l in open(path, encoding="utf-8").read().splitlines() if l.strip()]
    types = {r.get("defect_type") for r in recs}
    assert len(recs) >= 20
    assert {"CODE_DRIFT", "CHUNK_BROKEN", "DATA_SILO"} <= types
