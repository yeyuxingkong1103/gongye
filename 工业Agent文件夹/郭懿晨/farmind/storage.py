"""存储适配层（开发态文件模拟）。

用文件模拟 MySQL / MongoDB / Redis 三类存储，接口保持与真实组件一致：
- RelationalStore：结构化主数据（工单号唯一键、幂等 upsert）
- DocumentStore：文档型（工单全文、状态日志，按 id 建索引）
- CacheStore：带 TTL 与命中率统计的缓存（含配置版本失效）
生产态替换为 SQLAlchemy / pymongo / redis 即可，业务代码不变。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import get_settings


class RelationalStore:
    """关系型存储模拟：单表 dict + 唯一键幂等 upsert。"""

    def __init__(self, table: str, pk: str = "id") -> None:
        self.table = table
        self.pk = pk
        self._rows: Dict[str, Dict[str, Any]] = {}
        settings = get_settings()
        self.path = settings.storage_dir / f"rel_{table}.jsonl"

    def upsert(self, record: Dict[str, Any]) -> bool:
        """按主键幂等写入，返回是否为新增。"""
        key = str(record[self.pk])
        is_new = key not in self._rows
        self._rows[key] = dict(record)
        return is_new

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self._rows.get(str(key))

    def query(self, predicate: Callable[[Dict[str, Any]], bool]) -> List[Dict[str, Any]]:
        """按谓词过滤返回列表。"""
        return [r for r in self._rows.values() if predicate(r)]

    def all(self) -> List[Dict[str, Any]]:
        return list(self._rows.values())

    def count(self) -> int:
        return len(self._rows)

    def flush(self) -> None:
        """落盘（JSONL，一行一条）。"""
        with self.path.open("w", encoding="utf-8") as f:
            for row in self._rows.values():
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


class DocumentStore:
    """文档型存储模拟：集合 + 按字段索引。"""

    def __init__(self, collection: str) -> None:
        self.collection = collection
        self._docs: List[Dict[str, Any]] = []
        self._index: Dict[str, Dict[str, int]] = {}  # field -> value -> position
        settings = get_settings()
        self.path = settings.storage_dir / f"doc_{collection}.jsonl"

    def ensure_index(self, field: str) -> None:
        """为字段建立索引（读取时 O(1) 定位）。"""
        idx: Dict[str, int] = {}
        for pos, doc in enumerate(self._docs):
            if field in doc:
                idx[str(doc[field])] = pos
        self._index[field] = idx

    def insert(self, doc: Dict[str, Any]) -> None:
        """插入文档并增量维护已有索引。"""
        self._docs.append(dict(doc))
        pos = len(self._docs) - 1
        for field, idx in self._index.items():
            if field in doc:
                idx[str(doc[field])] = pos

    def find_by(self, field: str, value: Any) -> List[Dict[str, Any]]:
        """按字段等值查询（走索引）。"""
        idx = self._index.get(field)
        if idx and str(value) in idx:
            return [self._docs[idx[str(value)]]]
        return [d for d in self._docs if str(d.get(field)) == str(value)]

    def find(self, predicate: Callable[[Dict[str, Any]], bool]) -> List[Dict[str, Any]]:
        return [d for d in self._docs if predicate(d)]

    def all(self) -> List[Dict[str, Any]]:
        return list(self._docs)

    def flush(self) -> None:
        with self.path.open("w", encoding="utf-8") as f:
            for doc in self._docs:
                f.write(json.dumps(doc, ensure_ascii=False) + "\n")


class CacheStore:
    """缓存模拟：TTL + 命中率 + 配置版本失效。"""

    def __init__(self) -> None:
        self._data: Dict[str, tuple[Any, float]] = {}  # key -> (value, expire_ts)
        self.hits = 0
        self.misses = 0
        self.config_version = "v1"

    def _now(self) -> float:
        return time.time()

    def set(self, key: str, value: Any, ttl: float = 300.0) -> None:
        """写入缓存并设置过期时间（秒）。"""
        self._data[key] = (value, self._now() + ttl)

    def get(self, key: str) -> Optional[Any]:
        """读取缓存，命中计数；过期视为未命中。"""
        item = self._data.get(key)
        if item is None:
            self.misses += 1
            return None
        value, expire = item
        if self._now() > expire:
            del self._data[key]
            self.misses += 1
            return None
        self.hits += 1
        return value

    def make_key(self, query: str, namespace: str = "retrieval") -> str:
        """生成带配置版本的缓存键；配置版本变化自动失效旧缓存。"""
        import hashlib
        qh = hashlib.md5(query.encode("utf-8")).hexdigest()[:16]
        return f"{namespace}:{self.config_version}:{qh}"

    def bump_version(self, new_version: str) -> None:
        """切换检索配置版本，使旧键失效。"""
        self.config_version = new_version
        self._data.clear()

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return round(self.hits / total, 4) if total else 0.0

    def stats(self) -> dict:
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": self.hit_rate, "size": len(self._data),
                "config_version": self.config_version}
