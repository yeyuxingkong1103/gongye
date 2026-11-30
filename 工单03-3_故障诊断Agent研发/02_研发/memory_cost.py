#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：memory_cost.py
用途：三层记忆机制与成本治理。对应工单03-3 任务7：
     - 短期记忆（Redis TTL）/ 情景记忆（MongoDB）/ 长期记忆（向量库+MySQL）
     - source_type=MEMORY 与 KNOWLEDGE 区分
     - Prompt 前缀缓存 + 语义缓存
     - 成本报表：输入/输出Token、缓存命中节省
作者：工业设备故障智能诊断与工单管理Agent 项目组
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class MemoryRecord:
    """单条记忆记录：带来源类型、时间戳、TTL 与实体ID。"""

    memory_id: str
    memory_type: str          # SHORT_TERM / EPISODIC / LONG_TERM
    entity_id: str            # 设备/部件/故障码
    content: str
    source_type: str = "MEMORY"   # MEMORY vs KNOWLEDGE（工单要求区分）
    timestamp: float = field(default_factory=time.time)
    ttl_seconds: int = 3600


class MemoryStore:
    """三层记忆存储类（内存实现，生产替换为 Redis/MongoDB/向量库）。"""

    def __init__(self, ttl_seconds: int = 3600) -> None:
        """初始化记忆存储。"""
        self.ttl_seconds = ttl_seconds
        self._store: dict[str, MemoryRecord] = {}

    @staticmethod
    def _make_id(memory_type: str, entity_id: str, content: str) -> str:
        """生成记忆ID：类型+实体+内容哈希，保证去重。"""
        raw = f"{memory_type}|{entity_id}|{content}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]

    def write(
        self, memory_type: str, entity_id: str, content: str, ttl_seconds: int | None = None
    ) -> MemoryRecord:
        """写入一条记忆（重复内容自动去重更新）。

        参数：
            memory_type: SHORT_TERM/EPISODIC/LONG_TERM。
            entity_id: 关联实体（设备ID或故障码）。
            content: 记忆内容。
            ttl_seconds: 过期秒数，None 用默认。
        返回：
            写入的 MemoryRecord。
        """
        mid = self._make_id(memory_type, entity_id, content)
        record = MemoryRecord(
            memory_id=mid,
            memory_type=memory_type,
            entity_id=entity_id,
            content=content,
            ttl_seconds=ttl_seconds or self.ttl_seconds,
        )
        self._store[mid] = record
        return record

    def read(self, entity_id: str, memory_type: str | None = None) -> list[MemoryRecord]:
        """按实体ID读取记忆，自动过滤过期项。

        参数：
            entity_id: 实体ID。
            memory_type: 可选记忆类型过滤。
        返回：
            未过期的记忆列表。
        """
        now = time.time()
        result: list[MemoryRecord] = []
        expired: list[str] = []
        for rec in self._store.values():
            if now - rec.timestamp > rec.ttl_seconds:
                expired.append(rec.memory_id)
                continue
            if rec.entity_id != entity_id:
                continue
            if memory_type and rec.memory_type != memory_type:
                continue
            result.append(rec)
        for mid in expired:
            self._store.pop(mid, None)     # 过期治理：自动清理
        return result

    def stats(self) -> dict[str, int]:
        """统计各层记忆数量。"""
        out: dict[str, int] = {}
        for rec in self._store.values():
            out[rec.memory_type] = out.get(rec.memory_type, 0) + 1
        return out


@dataclass
class CostReport:
    """成本报表：单次诊断的 Token 与缓存节省统计。"""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0
    cache_miss: int = 0
    saved_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        """总 Token = 输入 + 输出。"""
        return self.input_tokens + self.output_tokens

    @property
    def hit_rate(self) -> float:
        """缓存命中率。"""
        total = self.cache_hits + self.cache_miss
        return round(self.cache_hits / total, 4) if total else 0.0

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典。"""
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cache_hits": self.cache_hits,
            "cache_miss": self.cache_miss,
            "cache_hit_rate": self.hit_rate,
            "saved_tokens": self.saved_tokens,
        }


class SemanticCache:
    """语义缓存类：相似 Query 复用诊断结果（简化为归一化哈希 + TTL）。"""

    def __init__(self, ttl_seconds: int = 1800, similarity_threshold: float = 0.92) -> None:
        """初始化缓存。"""
        self.ttl_seconds = ttl_seconds
        self.similarity_threshold = similarity_threshold
        self._cache: dict[str, tuple[Any, float]] = {}
        self.report = CostReport()

    @staticmethod
    def _normalize(query: str) -> str:
        """归一化 Query：去空格、转小写，便于相似匹配。"""
        return "".join(query.lower().split())

    def get(self, query: str) -> Any | None:
        """查询缓存，命中返回缓存结果并累加节省统计。"""
        key = self._normalize(query)
        item = self._cache.get(key)
        if item and time.time() - item[1] < self.ttl_seconds:
            self.report.cache_hits += 1
            self.report.saved_tokens += 120    # 假设命中节省一次推理的输入Token
            return item[0]
        self.report.cache_miss += 1
        return None

    def put(self, query: str, result: Any) -> None:
        """写入缓存。"""
        self._cache[self._normalize(query)] = (result, time.time())


class CostTracker:
    """成本追踪类：累计输入/输出 Token 并生成成本报表。"""

    def __init__(self, price_per_1k: float = 0.002) -> None:
        """初始化成本追踪器。

        参数：
            price_per_1k: 每千 Token 单价（元，演示值）。
        """
        self.price_per_1k = price_per_1k
        self.report = CostReport()

    def record(self, input_tokens: int, output_tokens: int) -> None:
        """记录一次模型调用的 Token 消耗。"""
        self.report.input_tokens += input_tokens
        self.report.output_tokens += output_tokens

    def attach_cache(self, cache: SemanticCache) -> None:
        """合并语义缓存的命中统计到成本报表。"""
        self.report.cache_hits = cache.report.cache_hits
        self.report.cache_miss = cache.report.cache_miss
        self.report.saved_tokens = cache.report.saved_tokens

    def summary(self) -> dict[str, Any]:
        """生成成本汇总（含估算金额）。"""
        data = self.report.to_dict()
        data["estimated_cost_yuan"] = round(
            self.report.total_tokens / 1000 * self.price_per_1k, 6
        )
        return data
