# -*- coding: utf-8 -*-
"""Query 改写服务：注入过滤 → 黑话标准化 → Redis 缓存 → 异步并发批量改写。

* 缓存键：``sha1(原始 Query)`` + 改写字典版本，TTL 默认 3600s；
* 批量改写使用 ``asyncio.Semaphore`` 控制并发，逐条记录耗时，与串行估算对比；
* 离线环境无 LLM Key 时使用规则引擎，并以固定时延模拟一次"大模型改写往返"，
  用于验证并发骨架与加速比；Token 成本按"等价 LLM Token"口径统计，口径写进报告。
"""
from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..common.cache import HotCache
from ..common.utils import percentile
from .inject_guard import InjectionGuard
from .normalizer import IndustrialNormalizer

# 模拟一次线上 LLM 改写往返（毫秒）；仅缓存未命中时发生
SIM_LATENCY_MS = float(os.getenv("WO32_REWRITE_LATENCY_MS", "60"))
PROMPT_TEMPLATE_TOKENS = 96  # 系统提示 + few-shot + 指令的等价 Token


@dataclass
class RewriteResult:
    raw_query: str
    clean_query: str
    normalized_query: str
    entities: Dict
    candidates: List[Dict] = field(default_factory=list)
    slang_used: List[str] = field(default_factory=list)
    injections: List[Dict] = field(default_factory=list)
    from_cache: bool = False
    llm_tokens: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict:
        return {
            "raw_query": self.raw_query, "clean_query": self.clean_query,
            "normalized_query": self.normalized_query, "entities": self.entities,
            "candidates": self.candidates, "slang_used": self.slang_used,
            "injections": self.injections, "from_cache": self.from_cache,
            "llm_tokens": self.llm_tokens, "elapsed_ms": self.elapsed_ms,
        }


class QueryRewriter:
    """同步改写单条（规则引擎 + 缓存），供异步批量与 HTTP 接口复用。"""

    def __init__(self, normalizer: Optional[IndustrialNormalizer] = None,
                 guard: Optional[InjectionGuard] = None,
                 cache: Optional[HotCache] = None) -> None:
        self.normalizer = normalizer or IndustrialNormalizer()
        self.guard = guard or InjectionGuard()
        self.cache = cache or HotCache(namespace="rewrite")
        self.version = f"rewrite-{self.normalizer.version}"

    def _tokens(self, clean: str, normalized: str) -> int:
        return int(PROMPT_TEMPLATE_TOKENS + len(clean) * 0.7 + len(normalized) * 0.7)

    def rewrite(self, query: str, trace_id: str = "") -> RewriteResult:
        start = time.perf_counter()
        guarded = self.guard.filter(query, trace_id)
        payload = {"kind": "rewrite", "version": self.version, "q": guarded.clean_query}
        cached = self.cache.get(payload)
        if cached:
            return RewriteResult(
                raw_query=query, clean_query=guarded.clean_query,
                normalized_query=cached["normalized_query"], entities=cached["entities"],
                candidates=cached.get("candidates", []), slang_used=cached.get("slang_used", []),
                injections=guarded.injections, from_cache=True, llm_tokens=0,
                elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
            )
        result = self.normalizer.normalize(guarded.clean_query)
        tokens = self._tokens(guarded.clean_query, result["normalized_query"])
        self.cache.set(payload, {
            "normalized_query": result["normalized_query"], "entities": result["entities"],
            "candidates": result["candidates"], "slang_used": result["slang_used"],
            "llm_tokens": tokens,
        })
        return RewriteResult(
            raw_query=query, clean_query=guarded.clean_query,
            normalized_query=result["normalized_query"], entities=result["entities"],
            candidates=result["candidates"], slang_used=result["slang_used"],
            injections=guarded.injections, from_cache=False, llm_tokens=tokens,
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    async def rewrite_async(self, query: str, trace_id: str = "",
                            simulate_latency: bool = True) -> RewriteResult:
        """缓存未命中时在线程池中执行，并模拟一次 LLM 往返时延。"""
        probe = {"kind": "rewrite", "version": self.version, "q": query}
        if self.cache.peek(probe):
            return await asyncio.to_thread(self.rewrite, query, trace_id)

        def _work() -> RewriteResult:
            if simulate_latency and SIM_LATENCY_MS > 0:
                time.sleep(SIM_LATENCY_MS / 1000)
            return self.rewrite(query, trace_id)

        return await asyncio.to_thread(_work)

    async def rewrite_batch(self, queries: List[str], concurrency: int | None = None,
                            simulate_latency: bool = True) -> Dict:
        """并发改写批量 Query，返回结果与并发/串行对比统计。"""
        limit = max(1, int(concurrency or os.getenv("WO32_REWRITE_CONCURRENCY", "8")))
        semaphore = asyncio.Semaphore(limit)
        misses = 0
        before_stats = self.cache.stats()

        async def _one(index: int, query: str) -> RewriteResult:
            nonlocal misses
            async with semaphore:
                before = self.cache.stats()
                result = await self.rewrite_async(query, trace_id=f"batch-{index}",
                                                  simulate_latency=simulate_latency)
                if self.cache.stats()["misses"] > before["misses"]:
                    misses += 1
                return result

        wall_start = time.perf_counter()
        results = await asyncio.gather(*[_one(i, q) for i, q in enumerate(queries)])
        wall_ms = (time.perf_counter() - wall_start) * 1000
        durations = [r.elapsed_ms for r in results]
        # 串行估算：未命中条目各自耗时（含模拟时延）之和 + 命中条目实际耗时
        serial_ms = sum(max(d, SIM_LATENCY_MS) if not r.from_cache else d
                        for d, r in zip(durations, results))
        stats_cache = self.cache.stats()
        delta_hits = stats_cache["hits"] - before_stats["hits"]
        delta_total = (stats_cache["hits"] + stats_cache["misses"]) - \
            (before_stats["hits"] + before_stats["misses"])
        return {
            "count": len(results), "concurrency": limit,
            "wall_ms": round(wall_ms, 2), "avg_ms": round(sum(durations) / max(1, len(durations)), 2),
            "p50_ms": percentile(durations, 50), "p95_ms": percentile(durations, 95),
            "serial_estimate_ms": round(serial_ms, 2),
            "speedup": round(serial_ms / wall_ms, 2) if wall_ms else 0.0,
            "cache_hit_rate": round(delta_hits / delta_total, 4) if delta_total else 0.0,
            "cache": stats_cache,
            "llm_tokens_used": sum(r.llm_tokens for r in results),
            "results": [r.to_dict() for r in results],
        }
