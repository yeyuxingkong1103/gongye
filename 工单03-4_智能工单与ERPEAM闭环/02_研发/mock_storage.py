#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：内存版 MySQL / Redis / MongoDB 模拟层与性能监视器。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：保持与真实驱动同名接口（insert_if_absent/set/get/lpush/insert/find），
      便于后续替换为真实 MySQL/Redis/PyMongo 而不改业务代码。
"""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable


class InMemoryMySQL:
    """模拟 MySQL：以 workorder_id 为唯一键实现幂等，另存状态变更日志。"""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.state_log: list[dict[str, Any]] = []

    def insert_if_absent(self, workorder_id: str, row: dict[str, Any]) -> bool:
        """唯一键幂等插入；已存在返回 False，模拟 UNIQUE 约束。"""
        if workorder_id in self.rows:
            return False
        self.rows[workorder_id] = dict(row)
        return True

    def update(self, workorder_id: str, changes: dict[str, Any]) -> None:
        """更新工单字段并自动记录变更前值/变更后值/时间。"""
        if workorder_id not in self.rows:
            return
        before = self.rows[workorder_id].copy()
        self.rows[workorder_id].update(changes)
        self.state_log.append({
            "workorder_id": workorder_id, "before": before, "after": self.rows[workorder_id].copy(),
            "operator": changes.get("_operator", "system"), "ts": time.time(),
        })

    def get(self, workorder_id: str) -> dict[str, Any] | None:
        """按工单号查询主数据。"""
        return self.rows.get(workorder_id)

    def find_by_idempotency(self, key: str) -> dict[str, Any] | None:
        """按幂等键回查，用于重试时返回既有工单。"""
        for row in self.rows.values():
            if row.get("idempotency_key") == key:
                return row
        return None


class InMemoryRedis:
    """模拟 Redis：字符串缓存（含 TTL）、SETNX 幂等锁、队列。"""

    def __init__(self) -> None:
        self.store: dict[str, tuple[str, float]] = {}
        self.queues: dict[str, list[str]] = defaultdict(list)
        self.locks: set[str] = set()

    def set(self, key: str, value: str, ttl: int = 0) -> None:
        """写入键值；ttl>0 时记录过期时间。"""
        expire = time.time() + ttl if ttl > 0 else 0.0
        self.store[key] = (value, expire)

    def get(self, key: str) -> str | None:
        """读取键值，过期自动失效。"""
        item = self.store.get(key)
        if not item:
            return None
        value, expire = item
        if expire and time.time() > expire:
            self.store.pop(key, None)
            return None
        return value

    def setnx(self, key: str) -> bool:
        """分布式锁语义：仅当 key 不存在时设置成功。"""
        if key in self.locks:
            return False
        self.locks.add(key)
        return True

    def lpush(self, queue: str, value: str) -> None:
        """入队（头插）。"""
        self.queues[queue].insert(0, value)

    def lpop(self, queue: str) -> str | None:
        """出队。"""
        return self.queues[queue].pop() if self.queues[queue] else None


class InMemoryMongoDB:
    """模拟 MongoDB：集合 + workorder_id 索引 + 事件日志。"""

    def __init__(self) -> None:
        self.collections: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.indexes: dict[str, str] = {}

    def create_index(self, collection: str, field_name: str) -> None:
        """声明索引（演示用，仅登记）。"""
        self.indexes[collection] = field_name

    def insert(self, collection: str, doc: dict[str, Any]) -> dict[str, Any]:
        """插入文档并补充系统时间戳。"""
        item = dict(doc)
        item.setdefault("inserted_at", time.strftime("%Y-%m-%dT%H:%M:%S+08:00"))
        self.collections[collection].append(item)
        return item

    def find(self, collection: str, **query: Any) -> list[dict[str, Any]]:
        """按等值条件查询文档。"""
        return [d for d in self.collections[collection]
                if all(d.get(k) == v for k, v in query.items())]


@dataclass
class PerfRecord:
    """单次调用耗时记录。"""
    name: str
    ms: float


class PerformanceMonitor:
    """性能监视器：记录调用耗时并计算 p95/p99。"""

    def __init__(self) -> None:
        self.records: list[PerfRecord] = []

    def measure(self, name: str, fn: Callable[[], Any]) -> Any:
        """同步测量函数耗时。"""
        start = time.perf_counter()
        try:
            return fn()
        finally:
            self.records.append(PerfRecord(name, (time.perf_counter() - start) * 1000))

    async def ameasure(self, name: str, coro: Any) -> Any:
        """异步测量协程耗时。"""
        start = time.perf_counter()
        try:
            return await coro
        finally:
            self.records.append(PerfRecord(name, (time.perf_counter() - start) * 1000))

    def percentile(self, name: str, p: float = 0.95) -> float:
        """按名称计算分位耗时（ms），无记录返回 0。"""
        values = sorted(r.ms for r in self.records if r.name == name)
        if not values:
            return 0.0
        idx = min(len(values) - 1, int(len(values) * p))
        return round(values[idx], 2)
