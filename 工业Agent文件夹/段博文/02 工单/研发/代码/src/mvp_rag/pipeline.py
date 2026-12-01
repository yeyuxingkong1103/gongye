# -*- coding: utf-8 -*-
"""
MVP 全链路编排
==============
把"加载 → 固定切块 → 向量化 → 入库 → 检索 → 生成 → 留痕"串成一条可复用管线，
供 Streamlit 白盒工作台与批量评测脚本共同调用（同一份代码，避免"演示一套、评测另一套"）。

对外核心 API：
    MvpPipeline.build_index(rebuild=False)     # 建库/载入索引
    MvpPipeline.query(question) -> QueryResult # 单次问答
    MvpPipeline.set_pipeline_stats()           # 资产与索引统计
"""
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from .chunker import Chunk, RecursiveCharacterTextSplitter
from .config import SETTINGS
from .embedder import BaseEmbedder, build_embedder
from .generator import BaseGenerator, build_generator
from .loader import TextLoader
from .token_utils import timer
from .vector_store import HnswVectorStore, SearchHit


@dataclass
class QueryResult:
    """一次问答的完整白盒记录（工作台直接渲染这个对象）。"""
    query: str
    answer: str
    hits: List[SearchHit]
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    embed_ms: float
    search_ms: float
    generate_ms: float
    mode: str

    def to_record(self) -> dict:
        """转 JSON 记录，供 badcases_pool.jsonl / 评测结果落盘。"""
        return {
            "query": self.query,
            "answer": self.answer,
            "retrieved_chunks": [h.to_dict() for h in self.hits],
            "latency_ms": self.latency_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "mode": self.mode,
        }


class MvpPipeline:
    """MVP 通用 RAG 管线（纯稠密检索，无混合检索、无图谱、无安全拦截）。"""

    def __init__(self, use_cache: bool = True):
        self.settings = SETTINGS
        self.use_cache = use_cache
        self.loader = TextLoader()
        self.splitter = RecursiveCharacterTextSplitter()
        self.embedder: BaseEmbedder = None      # 建库时确定
        self.store = HnswVectorStore()
        self.generator: BaseGenerator = build_generator()
        self.documents = []
        self.assets: dict = {}
        self._ready = False

    # ------------------------------------------------------------------ 建库
    def build_index(self, rebuild: bool = False) -> dict:
        """构建（或载入）索引，返回索引统计。"""
        docs = self.loader.load_all()
        self.documents = docs
        self.assets = self.loader.stats(docs)

        # 只有"无需 fit 的后端"才能直接复用磁盘索引；LSA 必须重建
        can_reuse = SETTINGS.embed_backend not in ("lsa", "tfidf_svd")
        if not rebuild and self.use_cache and can_reuse and self.store.load():
            self.embedder = build_embedder([], backend=SETTINGS.embed_backend)
            self._ready = True
            print("[pipeline] 已载入缓存索引：%d 个切片" % len(self.store.chunks))
            return self.stats()

        chunks: List[Chunk] = self.splitter.split_documents(docs)
        texts = [c.text for c in chunks]
        self.embedder = build_embedder(texts)
        vectors = self.embedder.encode(texts)
        self.store = HnswVectorStore()
        self.store.build(vectors, chunks)
        if self.use_cache:
            self.store.save()
        self._ready = True
        print("[pipeline] 建库完成：%d 份文档 → %d 个切片（chunk_size=%d, overlap=%d）"
              % (len(docs), len(chunks), SETTINGS.chunk_size, SETTINGS.chunk_overlap))
        return self.stats()

    def ensure_ready(self) -> None:
        """懒加载：首次调用 query 时自动建库，避免脚本忘记初始化。"""
        if not self._ready:
            self.build_index()

    # ------------------------------------------------------------------ 问答
    def query(self, question: str) -> QueryResult:
        """执行一次"向量化 → Top-3 检索 → 生成"的完整链路。"""
        self.ensure_ready()

        with timer() as t_embed:
            qvec = self.embedder.encode([question])[0]
        with timer() as t_search:
            hits = self.store.search(qvec, k=SETTINGS.top_k)
        with timer() as t_gen:
            answer = self.generator.generate(question, hits)

        return QueryResult(
            query=question,
            answer=answer.text,
            hits=hits,
            latency_ms=round(t_embed["ms"] + t_search["ms"] + t_gen["ms"], 1),
            prompt_tokens=answer.prompt_tokens,
            completion_tokens=answer.completion_tokens,
            embed_ms=t_embed["ms"],
            search_ms=t_search["ms"],
            generate_ms=t_gen["ms"],
            mode=answer.mode,
        )

    # ------------------------------------------------------------------ 统计
    def stats(self) -> dict:
        """汇总资产与索引统计，供验收脚本/报告引用。"""
        return {
            "assets": self.assets,
            "index": self.store.stats() if self.store.index is not None else {},
            "embedder": self.embedder.name if self.embedder else "",
            "generator": self.generator.mode,
            "chunk_size": SETTINGS.chunk_size,
            "chunk_overlap": SETTINGS.chunk_overlap,
            "top_k": SETTINGS.top_k,
            "dim": SETTINGS.embedding_dim,
        }

    # ------------------------------------------------------------------ 留痕
    def append_badcase(self, result: QueryResult, defect_type: str, note: str = "") -> dict:
        """把一次问答 + 人工/自动缺陷标记追加写入 badcases_pool.jsonl。"""
        record = result.to_record()
        record["defect_type"] = defect_type
        record["note"] = note
        record["source"] = "mvp_debugger"
        path = Path(SETTINGS.badcase_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record
