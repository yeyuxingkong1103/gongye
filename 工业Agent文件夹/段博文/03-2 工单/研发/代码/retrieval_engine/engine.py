# -*- coding: utf-8 -*-
"""诊断引擎：串起“改写 → 缓存 → 混合召回 → 精排 → 答案编排”的完整链路。"""
import time
from typing import List, Tuple

from . import config
from .cache import QueryCache
from .data import KnowledgeBase
from .diagnosis import DiagnosisComposer
from .models import DiagnosisResult, FusedHit
from .pipeline import HybridRetriever
from .rewrite import QueryRewriter
from .utils import short_hash


class DiagnosisEngine:
    """工业故障诊断问答引擎（对外唯一入口）。"""

    def __init__(self, kb: KnowledgeBase = None, use_cache: bool = True) -> None:
        config.ensure_dirs()
        self.kb = kb or KnowledgeBase()
        self.retriever = HybridRetriever(self.kb)
        self.rewriter = QueryRewriter()
        self.composer = DiagnosisComposer()
        self.cache = QueryCache() if use_cache else None
        self.stats = {"queries": 0, "cache_hits": 0, "blocked": 0}

    async def answer(self, query: str, topk: int = None) -> DiagnosisResult:
        """端到端问答：返回答案、引用、Token 与分阶段耗时。"""
        start = time.perf_counter()
        self.stats["queries"] += 1
        rewrite = await self.rewriter.rewrite(query)
        if rewrite.blocked:
            self.stats["blocked"] += 1

        hits, cache_hit = await self._retrieve(rewrite.normalized_query, rewrite.entities, topk)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        result = self.composer.compose(
            query=query, hits=hits, rewrite_tokens=config.LLM_REWRITE_PROMPT if rewrite.source == "rules+llm" else 0,
            latency_ms=latency_ms, cache_hit=cache_hit, blocked=rewrite.blocked,
            stage_ms={"rewrite_ms": rewrite.rewrite_ms, "total_ms": latency_ms},
        )
        return result

    async def _retrieve(self, query: str, entities: List[str], topk: int = None
                        ) -> Tuple[List[FusedHit], bool]:
        """带缓存的召回；缓存只存结果，不存答案（答案模板可热更新）。"""
        key = short_hash(f"{config.VERSION_TAG}|{query}|{topk or config.FINAL_TOP_K}")
        if self.cache:
            cached = self.cache.get(key)
            if cached:
                self.stats["cache_hits"] += 1
                return [FusedHit(**row) for row in cached], True
        hits, stage = await self.retriever.retrieve(query, entities, topk)
        if self.cache and hits:
            rows = []
            for hit in hits:
                row = hit.to_dict()
                rows.append(row)
            self.cache.set(key, rows)
        self.last_stage = stage
        return hits, False

    def flush(self) -> None:
        """缓存落盘，便于离线统计命中率。"""
        if self.cache:
            self.cache.flush()
