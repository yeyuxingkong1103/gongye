"""工单02 —— 通用 RAG MVP 最小闭环。

刻意复现业内常见 Baseline：通用固定字符切块 + 单路稠密检索 + 简单
Prompt，保留其缺陷（表格切碎、短码漂移、无动态数据），作为后续工单
03 的对照基线。每个环节均可观测（召回 Chunk、分数、字符长度、耗时、Token）。
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# 允许从任意工作目录导入根级共享库 farmind
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import Settings, get_settings       # noqa: E402
from farmind.embedding import EmbeddingModel             # noqa: E402
from farmind.llm import LLMClient                        # noqa: E402
from farmind.loader import KbLoader                      # noqa: E402
from farmind.models import Chunk                         # noqa: E402
from farmind.store import VectorStore                    # noqa: E402
from farmind.text import FixedChunker                    # noqa: E402

# MVP 简单 Prompt（无安全红线拦截，正是缺陷来源之一）
MVP_PROMPT = """你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。
背景知识：{context}
用户问题：{query}
请给出清晰的排查与维修步骤："""


@dataclass
class ChunkCard:
    """白盒透视窗的一张召回卡片。"""
    chunk_id: str
    source: str
    section: str
    score: float
    char_len: int
    content: str

    def to_dict(self) -> dict:
        return {
            "chunk_id": self.chunk_id, "source": self.source,
            "section": self.section, "score": round(self.score, 4),
            "char_len": self.char_len, "content": self.content,
        }


@dataclass
class AnswerResult:
    """一次问答的完整可观测结果。"""
    query: str
    answer: str
    chunks: List[ChunkCard] = field(default_factory=list)
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> dict:
        return {
            "query": self.query, "answer": self.answer,
            "chunks": [c.to_dict() for c in self.chunks],
            "latency_ms": round(self.latency_ms, 2),
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


class MvpRagPipeline:
    """通用 RAG 最小闭环：建库 → 检索 → 生成 → 可观测。"""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.embedder = EmbeddingModel(self.settings)
        self.llm = LLMClient(self.settings)
        self.store = VectorStore(self.embedder)
        self.chunker = FixedChunker(
            self.settings.fixed_chunk_size, self.settings.fixed_chunk_overlap
        )
        self._built = False
        self.chunk_count = 0

    def build_index(self, kb_dir: Optional[Path] = None) -> int:
        """加载知识库 → 固定切块 → 向量入库，返回 Chunk 数。"""
        loader = KbLoader(kb_dir or self.settings.kb_dir)
        docs = loader.load()
        chunks: List[Chunk] = []
        for doc in docs:
            chunks.extend(self.chunker.chunk_document(doc))
        self.chunk_count = self.store.upsert(chunks)
        self._built = True
        return self.chunk_count

    def retrieve(self, query: str, top_k: Optional[int] = None) -> List[Tuple[Chunk, float]]:
        """单路稠密检索（Dense-only），返回 Top-K。"""
        if not self._built:
            self.build_index()
        return self.store.search(query, top_k=top_k or self.settings.final_top_k)

    def _build_prompt(self, query: str, chunks: List[Chunk]) -> str:
        """拼接背景与问题（简单截断，不感知结构，保留缺陷）。"""
        context = "\n\n".join(c.content for c in chunks)
        return MVP_PROMPT.format(context=context, query=query)

    def answer(self, query: str, top_k: Optional[int] = None) -> AnswerResult:
        """端到端问答：检索 → 拼 Prompt → 生成 → 记录耗时与 Token。"""
        t0 = time.perf_counter()
        hits = self.retrieve(query, top_k)
        prompt = self._build_prompt(query, [c for c, _ in hits])
        answer_text = self.llm.generate(prompt, tag="mvp_answer")
        latency = (time.perf_counter() - t0) * 1000
        last = self.llm.calls[-1] if self.llm.calls else None
        return AnswerResult(
            query=query, answer=answer_text,
            chunks=[ChunkCard(c.chunk_id, c.source, c.section, s, len(c.content), c.content)
                    for c, s in hits],
            latency_ms=latency,
            prompt_tokens=last.prompt_tokens if last else 0,
            completion_tokens=last.completion_tokens if last else 0,
        )

    def batch_answer(self, queries: List[str], top_k: Optional[int] = None) -> List[AnswerResult]:
        """批量问答（串行，模拟 MVP 未做并发优化）。"""
        return [self.answer(q, top_k) for q in queries]

    def cost_report(self) -> Dict:
        """汇总成本：Embedding + LLM。"""
        return {"embedding": self.embedder.cost_report(), "llm": self.llm.cost_report()}


if __name__ == "__main__":
    pipe = MvpRagPipeline()
    n = pipe.build_index()
    print(f"索引 Chunk 数: {n}")
    res = pipe.answer("主起升汇川变频器跳红灯报 ERR04，设备启动不了怎么办？")
    print("回答:", res.answer[:200])
    print("Top3:", [(c.source, c.section, round(c.score, 3)) for c in res.chunks])
    print("耗时ms:", round(res.latency_ms, 1), "Token:", res.total_tokens)
