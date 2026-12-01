# -*- coding: utf-8 -*-
"""热数据缓存：Redis 优先，缺省降级为进程内 TTL 缓存 + 落盘快照。

工单要求（任务1 要求 11）：热访问的资产目录快照写入 Redis。
未部署 Redis 时 backend=memory，快照仍写入
``data/store/redis_snapshot.json``，可被后续 Agent 直接读取。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .config import CONFIG
from .utils import json_read, json_write


class HotCache:
    """Redis / 内存 TTL 双后端缓存。"""

    def __init__(self, url: str = "", ttl_s: Optional[int] = None) -> None:
        self.url = url or CONFIG.REDIS_URL
        self.ttl_s = int(ttl_s or CONFIG.CACHE_TTL_S)
        self.backend = "memory"
        self._lock = threading.Lock()
        self._data: Dict[str, tuple] = {}
        self.hits = 0
        self.misses = 0
        self._redis = None
        if self.url:
            try:
                import redis  # type: ignore

                self._redis = redis.Redis.from_url(self.url, decode_responses=True)
                self._redis.ping()
                self.backend = "redis"
            except Exception:
                self._redis = None

    def get(self, key: str) -> Optional[Any]:
        if self._redis is not None:
            raw = self._redis.get(key)
            if raw is None:
                self.misses += 1
                return None
            self.hits += 1
            return _loads(raw)
        with self._lock:
            item = self._data.get(key)
            if item and item[1] > time.time():
                self.hits += 1
                return item[0]
            self._data.pop(key, None)
            self.misses += 1
            return None

    def set(self, key: str, value: Any, ttl_s: Optional[int] = None) -> None:
        ttl = int(ttl_s or self.ttl_s)
        if self._redis is not None:
            self._redis.setex(key, ttl, _dumps(value))
            return
        with self._lock:
            self._data[key] = (value, time.time() + ttl)

    def stats(self) -> Dict[str, Any]:
        total = self.hits + self.misses
        return {
            "backend": self.backend,
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
            "entries": self._redis.dbsize() if self._redis is not None else len(self._data),
        }

    def persist_snapshot(self, path: Optional[Path] = None) -> Path:
        """把内存缓存导出为 JSON 快照（Redis 后端导出最近写入键值）。"""
        out = Path(path or (CONFIG.STORE_DIR / "redis_snapshot.json"))
        if self._redis is not None:
            keys = [k for k in self._redis.scan_iter(count=500)][:200]
            data = {k: _loads(self._redis.get(k)) for k in keys}
        else:
            with self._lock:
                data = {k: v[0] for k, v in self._data.items()}
        json_write(out, {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                         "backend": self.backend, "data": data})
        return out


def _dumps(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def _loads(raw: str) -> Any:
    import json

    try:
        return json.loads(raw)
    except Exception:
        return raw
