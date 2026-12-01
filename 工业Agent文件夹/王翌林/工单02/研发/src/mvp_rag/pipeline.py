# -*- coding: utf-8 -*-
"""MVP 端到端 RAG 流水线。

链路：Query → 向量化 → Qdrant 稠密检索 Top-3 → 简单 Prompt → 生成回答。
全程记录耗时、Token 与召回明细，供白盒观测与批量评测使用。
"""
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .config import Config
from .embedder import BaseEmbedder, build_embedder
from .generator import BaseGenerator, build_generator
from .vector_store import QdrantStore, SearchHit


@dataclass
class QueryResult:
    """一次问答的完整可观测结果。"""

    query: str
    answer: str
    hits: List[SearchHit]
    latency_ms: float
    embed_ms: float
    search_ms: float
    generate_ms: float
    tokens_in: int
    tokens_out: int
    backend: str

    def to_dict(self, with_text: bool = True) -> Dict:
        return {
            "query": self.query,
            "answer": self.answer,
            "latency_ms": round(self.latency_ms, 2),
            "embed_ms": round(self.embed_ms, 2),
            "search_ms": round(self.search_ms, 2),
            "generate_ms": round(self.generate_ms, 2),
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "backend": self.backend,
            "retrieved_chunks": [h.to_dict() if with_text else {"doc_id": h.doc_id, "score": h.score}
                                 for h in self.hits],
        }


class RAGPipeline:
    """最小运行闭环的核心类。"""

    def __init__(
        self,
        embedder: BaseEmbedder,
        store: QdrantStore,
        generator: BaseGenerator,
        top_k: int = Config.TOP_K,
    ) -> None:
        self.embedder = embedder
        self.store = store
        self.generator = generator
        self.top_k = top_k

    # ---------------- 构建 ----------------
    @classmethod
    def load_default(cls, index_npz: Optional[Path] = None, top_k: int = Config.TOP_K) -> "RAGPipeline":
        """加载已建好的索引并组装流水线。"""
        npz = Path(index_npz or Config.INDEX_NPZ)
        if not npz.exists():
            raise FileNotFoundError(f"未找到索引文件 {npz}，请先运行 研发/src/tools/build_index.py")
        embedder = build_embedder()
        if hasattr(embedder, "warmup"):
            embedder.warmup()  # 主线程预加载，避免并发首调竞态
        store = QdrantStore()
        count = store.load(npz)
        if count == 0:
            raise RuntimeError("索引为空，请重建索引")
        return cls(embedder=embedder, store=store, generator=build_generator(), top_k=top_k)

    # ---------------- 查询 ----------------
    def retrieve(self, query: str, top_k: Optional[int] = None) -> List[SearchHit]:
        vec = self.embedder.encode_one(query, is_query=True)
        return self.store.search(vec, top_k or self.top_k)

    def query(self, query: str, top_k: Optional[int] = None) -> QueryResult:
        """执行一次完整问答并记录各阶段耗时。"""
        t0 = time.perf_counter()
        vec = self.embedder.encode_one(query, is_query=True)
        t1 = time.perf_counter()
        hits = self.store.search(vec, top_k or self.top_k)
        t2 = time.perf_counter()
        gen = self.generator.generate(query, hits)
        t3 = time.perf_counter()
        return QueryResult(
            query=query,
            answer=gen.answer,
            hits=hits,
            latency_ms=(t3 - t0) * 1000.0,
            embed_ms=(t1 - t0) * 1000.0,
            search_ms=(t2 - t1) * 1000.0,
            generate_ms=(t3 - t2) * 1000.0,
            tokens_in=gen.tokens_in,
            tokens_out=gen.tokens_out,
            backend=gen.backend,
        )
