# -*- coding: utf-8 -*-
"""缓存与队列：Redis 语义，本机降级为进程内 TTL 字典 + 线程安全队列。

用途：
- 工单状态缓存（带 TTL，状态变更时按 workorder 前缀失效）；
- 派工任务队列（支撑并发派工与去重）；
- ERP 库存热数据缓存（key 含契约版本，配置版本变更自动失效）。
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional

from ..config import CONFIG
from ..utils import now_iso

try:  # 可选真实 Redis
    import redis as _redis
except Exception:  # pragma: no cover
    _redis = None


class RedisStore:
    """TTL 缓存 + 队列；真实 Redis 可用时自动切换。"""

    def __init__(self, url: str = "", namespace: str = "wo034") -> None:
        self.namespace = namespace
        self._data: Dict[str, Dict] = {}
        self._queues: Dict[str, Deque[str]] = {}
        self._lock = threading.RLock()
        self.client = None
        if url and _redis is not None:
            try:  # pragma: no cover
                self.client = _redis.Redis.from_url(url, decode_responses=True)
                self.client.ping()
            except Exception:
                self.client = None
        self.backend = "redis" if self.client else "memory-ttl"

    def _key(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    # ---------------- cache ----------------
    def set(self, key: str, value: Dict, ttl_s: Optional[int] = None) -> None:
        ttl_s = int(ttl_s or CONFIG.ERP_CACHE_TTL_S)
        if self.client is not None:  # pragma: no cover
            self.client.setex(self._key(key), ttl_s, json.dumps(value, ensure_ascii=False))
            return
        with self._lock:
            self._data[self._key(key)] = {"value": value, "expire_at": time.time() + ttl_s,
                                          "updated_at": now_iso()}

    def get(self, key: str) -> Optional[Dict]:
        if self.client is not None:  # pragma: no cover
            raw = self.client.get(self._key(key))
            return json.loads(raw) if raw else None
        with self._lock:
            entry = self._data.get(self._key(key))
            if not entry:
                return None
            if entry["expire_at"] <= time.time():
                self._data.pop(self._key(key), None)
                return None
            return entry["value"]

    def invalidate_prefix(self, prefix: str) -> int:
        """配置/契约版本变更时批量失效（模拟 Redis SCAN + DEL）。"""
        if self.client is not None:  # pragma: no cover
            keys = list(self.client.keys(f"{self._key(prefix)}*"))
            return int(self.client.delete(*keys)) if keys else 0
        full = self._key(prefix)
        with self._lock:
            targets = [k for k in self._data if k.startswith(full)]
            for key in targets:
                self._data.pop(key, None)
        return len(targets)

    # ---------------- queue ----------------
    def push(self, queue: str, item: Dict, dedup_key: str = "") -> Dict:
        raw = json.dumps(item, ensure_ascii=False, default=str)
        if self.client is not None:  # pragma: no cover
            payload = f"{dedup_key}|{raw}" if dedup_key else raw
            self.client.rpush(self._key(f"q:{queue}"), payload)
            return {"queued": True, "dedup": False}
        with self._lock:
            dq = self._queues.setdefault(queue, deque())
            if dedup_key and any(str(x).startswith(f"{dedup_key}|") for x in dq):
                return {"queued": False, "dedup": True, "depth": len(dq)}
            dq.append(f"{dedup_key}|{raw}" if dedup_key else raw)
            return {"queued": True, "dedup": False, "depth": len(dq)}

    def pop(self, queue: str) -> Optional[Dict]:
        if self.client is not None:  # pragma: no cover
            raw = self.client.lpop(self._key(f"q:{queue}"))
        else:
            with self._lock:
                dq = self._queues.get(queue)
                raw = dq.popleft() if dq else None
        if not raw:
            return None
        if raw.startswith("{") or not raw.split("|", 1)[0]:
            return json.loads(raw)
        _, payload = raw.split("|", 1)
        return json.loads(payload)

    def queue_len(self, queue: str) -> int:
        if self.client is not None:  # pragma: no cover
            return int(self.client.llen(self._key(f"q:{queue}")))
        with self._lock:
            return len(self._queues.get(queue, deque()))

    def queue_snapshot(self, queue: str) -> List[Dict]:
        if self.client is not None:  # pragma: no cover
            return [json.loads(x.split("|", 1)[-1])
                    for x in self.client.lrange(self._key(f"q:{queue}"), 0, -1)]
        with self._lock:
            return [json.loads(x.split("|", 1)[-1]) if not x.startswith("{") else json.loads(x)
                    for x in list(self._queues.get(queue, deque()))]

    def stats(self) -> Dict:
        with self._lock:
            active = len([v for v in self._data.values() if v["expire_at"] > time.time()])
            queues = {name: len(dq) for name, dq in self._queues.items() if dq}
        return {"backend": self.backend, "active_keys": active, "queues": queues}
