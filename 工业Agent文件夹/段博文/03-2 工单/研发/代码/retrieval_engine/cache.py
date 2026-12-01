# -*- coding: utf-8 -*-
"""查询缓存：本地 JSON 实现 + Redis 可选。

缓存键 = 规范化查询的短哈希；值 = 召回结果（父块 ID、分数、特征）。
生产可切 Redis（配置 RAG_REDIS_URL），本地演示用 JSON 落盘，保证重启后可复用。
"""
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict

from . import config
from .utils import read_json, write_json


class QueryCache:
    """带 TTL 与容量上限的 LRU 缓存。"""

    def __init__(self, path: Path = None, ttl: int = None, maxsize: int = None) -> None:
        self.path = Path(path or config.CACHE_PATH)
        self.ttl = ttl or config.CACHE_TTL
        self.maxsize = maxsize or config.CACHE_MAX
        self.hits = 0
        self.misses = 0
        self.sets = 0
        self._redis = self._connect_redis()
        self._data: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        if not self._redis:
            for key, row in (read_json(self.path, {}) or {}).items():
                self._data[key] = row

    @staticmethod
    def _connect_redis():
        """配置了 Redis 才连接；连不上自动降级为本地缓存。"""
        if not config.REDIS_URL:
            return None
        try:
            import redis  # type: ignore
            client = redis.Redis.from_url(config.REDIS_URL, socket_connect_timeout=0.3)
            client.ping()
            return client
        except Exception:  # noqa: BLE001 - 依赖缺失或服务未启动均降级
            return None

    def get(self, key: str):
        """命中返回缓存值，否则返回 None。"""
        if self._redis:
            try:
                raw = self._redis.get(f"rag:{key}")
                if raw:
                    self.hits += 1
                    import json
                    return json.loads(raw)
            except Exception:  # noqa: BLE001
                pass
        row = self._data.get(key)
        if not row:
            self.misses += 1
            return None
        if time.time() - row["t"] > self.ttl:
            self._data.pop(key, None)
            self.misses += 1
            return None
        self._data.move_to_end(key)
        self.hits += 1
        return row["v"]

    def set(self, key: str, value: Any) -> None:
        """写入缓存，超容量时淘汰最久未用项。"""
        if self._redis:
            try:
                import json
                self._redis.setex(f"rag:{key}", self.ttl, json.dumps(value, ensure_ascii=False))
            except Exception:  # noqa: BLE001
                pass
        self._data[key] = {"t": time.time(), "v": value}
        self._data.move_to_end(key)
        while len(self._data) > self.maxsize:
            self._data.popitem(last=False)
        self.sets += 1

    def flush(self) -> None:
        """本地缓存落盘（Redis 模式无需）。"""
        if not self._redis:
            write_json(self.path, dict(self._data))

    def stats(self) -> Dict[str, Any]:
        """命中率统计。"""
        total = self.hits + self.misses
        return {
            "hits": self.hits, "misses": self.misses, "sets": self.sets,
            "hit_rate": round(self.hits / total * 100, 2) if total else 0.0,
            "size": len(self._data), "ttl": self.ttl, "backend": "redis" if self._redis else "local",
        }
