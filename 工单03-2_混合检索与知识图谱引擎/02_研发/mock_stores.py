#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 外部依赖的【教学演示替身】。
提供内存版 Redis(TTL)、确定性 Embedding、可故障注入的 Reranker、内存图查询。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
重要声明：这些类是教学替身，用于在无 Milvus/Redis/BGE Reranker/Neo4j 的环境
可复现运行；不伪装真实外部服务。生产环境请替换为真实客户端。
=============================================================================
"""
from __future__ import annotations

import asyncio
import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import Any

from demo_data import KnowledgeBase


@dataclass
class _CacheEntry:
    """缓存条目：值 + 过期时间戳（单调时钟）。"""
    value: Any
    expire_at: float


class MockRedis:
    """内存版 Redis 替身：支持 TTL、命中率统计、按前缀失效。"""

    def __init__(self) -> None:
        self._store: dict[str, _CacheEntry] = {}
        self.hits = 0
        self.misses = 0

    def set(self, key: str, value: Any, ttl: int = 3600) -> None:
        """写入键值并设置 TTL（秒）。"""
        self._store[key] = _CacheEntry(value, time.monotonic() + ttl)

    def get(self, key: str) -> Any | None:
        """读取键值；命中计数+1，未命中或过期则 miss+1 并返回 None。"""
        entry = self._store.get(key)
        if entry is None or entry.expire_at <= time.monotonic():
            self.misses += 1
            return None
        self.hits += 1
        return entry.value

    def invalidate_prefix(self, prefix: str) -> int:
        """按前缀失效：配置版本号变化时清掉旧缓存，返回删除条数。"""
        keys = [k for k in self._store if k.startswith(prefix)]
        for k in keys:
            del self._store[k]
        return len(keys)

    def hit_rate(self) -> float:
        """返回缓存命中率；无访问时返回 0。"""
        total = self.hits + self.misses
        return self.hits / total if total else 0.0

    def reset_stats(self) -> None:
        """清空命中率统计（不影响已缓存数据）。"""
        self.hits = 0
        self.misses = 0

    @property
    def size(self) -> int:
        return len(self._store)


class DeterministicEmbedding:
    """确定性 Embedding 替身：字符 n-gram 哈希投影，非真实语义向量。

    说明：真实环境应为 BGE/BCE 中文 Embedding 模型；此处用可复现的哈希
    投影模拟"共享词汇的文本向量更接近"，保证离线可运行与结果可复现。
    """

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        """将文本投影为 L2 归一化向量。"""
        vec = [0.0] * self.dim
        grams = self._ngrams(text)
        for g in grams:
            idx = int(hashlib.md5(g.encode("utf-8")).hexdigest()[:8], 16) % self.dim
            vec[idx] += 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    @staticmethod
    def _ngrams(text: str) -> list[str]:
        """生成 1/2/3 元中文字符片段与英文单词。"""
        clean = "".join(ch for ch in text if not ch.isspace())
        grams: list[str] = [clean[i] for i in range(len(clean))]
        grams += [clean[i:i + 2] for i in range(len(clean) - 1)]
        grams += [clean[i:i + 3] for i in range(len(clean) - 2)]
        return grams

    @staticmethod
    def token_count(text: str) -> int:
        """估算 Token 数：中文按字、英文按 4 字符 1 token 粗估。"""
        cn = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        other = sum(1 for ch in text if not ("\u4e00" <= ch <= "\u9fff"))
        return cn + other // 4

    @staticmethod
    def cosine(a: list[float], b: list[float]) -> float:
        """计算余弦相似度（向量已归一化时即点积）。"""
        return sum(x * y for x, y in zip(a, b))


@dataclass
class RerankerConfig:
    """Reranker 故障注入配置：用于验证超时/重试/降级链路。"""
    fail_mode: str = "ok"       # ok | timeout | error
    fail_times: int = 0         # 前 N 次调用注入故障
    delay_ms: int = 0           # 每次调用人为延迟


class MockReranker:
    """BGE Reranker 演示替身：关键词重叠打分 + 可选故障注入。"""

    def __init__(self, config: RerankerConfig | None = None) -> None:
        self.cfg = config or RerankerConfig()
        self.calls = 0

    async def score(self, query: str, text: str) -> float:
        """异步打分；按配置模拟延迟/超时/错误，验证降级链路。"""
        self.calls += 1
        if self.cfg.delay_ms:
            await asyncio.sleep(self.cfg.delay_ms / 1000)
        if self.calls <= self.cfg.fail_times:
            if self.cfg.fail_mode == "timeout":
                await asyncio.sleep(5)
            if self.cfg.fail_mode in ("timeout", "error"):
                raise TimeoutError("Reranker 调用失败（演示故障注入）")
        # 打分：查询词在候选文本中的覆盖率，故障码精确匹配额外加权
        terms = {t for t in query if "\u4e00" <= t <= "\u9fff"} | set(query.split())
        hits = sum(1 for t in terms if t in text)
        base = hits / max(len(terms), 1)
        for code in ("ERR04", "ERR02", "KM1", "QF2", "BF"):
            if code in query and code in text:
                base += 0.35
        return min(base, 1.0)


class MockNeo4j:
    """Neo4j 演示替身：基于三元组做一跳/二跳关系查询与路径追溯。"""

    def __init__(self, kb: KnowledgeBase) -> None:
        self.kb = kb

    def expand(self, entity: str, hops: int = 2) -> list[dict[str, str]]:
        """从实体出发做 BFS 扩展，返回关系路径证据列表。"""
        results: list[dict[str, str]] = []
        seen: set[str] = set()
        frontier = [entity]
        for _ in range(hops):
            nxt: list[str] = []
            for h in frontier:
                for a, r, b in self.kb.triples:
                    if a == h and b not in seen:
                        seen.add(b)
                        results.append({"head": a, "rel": r, "tail": b})
                        nxt.append(b)
            frontier = nxt
        return results


@dataclass
class CacheStats:
    """缓存与成本统计容器。"""
    token_saved: int = 0
    token_cost: int = 0
    calls_bypassed: int = 0
    extra: dict[str, int] = field(default_factory=dict)
