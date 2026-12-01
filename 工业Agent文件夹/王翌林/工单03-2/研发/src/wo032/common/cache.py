# -*- coding: utf-8 -*-
"""检索缓存：优先 Redis，未部署时使用同语义内存 TTL 缓存。

缓存键统一为 ``wo032:{namespace}:{sha1(payload)}``，payload 内含检索配置版本号，
配置变更后旧键自然失效。统计命中率、节省 Token 数，供成本管理验收。
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .config import CONFIG
from .utils import json_write, sha1_text


class HotCache:
    """带 TTL 与命中统计的键值缓存（Redis → 内存降级）。"""

    backend = "memory"

    def __init__(self, namespace: str = "retrieval", ttl_s: int | None = None,
                 redis_url: str | None = None) -> None:
        self.namespace = namespace
        self.ttl_s = int(CONFIG.CACHE_TTL_S if ttl_s is None else ttl_s)
        self._memory: Dict[str, Tuple[float, str]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.saved_tokens = 0
        self._client = None
        url = redis_url if redis_url is not None else CONFIG.REDIS_URL
        if url:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(url, decode_responses=True)
                client.ping()
                self._client = client
                self.backend = "redis"
            except Exception:
                self._client = None
                self.backend = "memory（Redis 不可用，降级）"

    def _key(self, payload: Dict) -> str:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return f"wo032:{self.namespace}:{sha1_text(raw)}"

    def get(self, payload: Dict) -> Optional[Any]:
        key = self._key(payload)
        if self._client is not None:
            try:
                raw = self._client.get(key)
                if raw is None:
                    self.misses += 1
                    return None
                self.hits += 1
                return json.loads(raw)
            except Exception:
                self._client = None
                self.backend = "memory（Redis 异常，降级）"
        with self._lock:
            item = self._memory.get(key)
            if not item:
                self.misses += 1
                return None
            expire_at, raw = item
            if expire_at < time.time():
                self._memory.pop(key, None)
                self.misses += 1
                return None
            self.hits += 1
            return json.loads(raw)

    def set(self, payload: Dict, value: Any) -> None:
        key = self._key(payload)
        raw = json.dumps(value, ensure_ascii=False)
        if self._client is not None:
            try:
                self._client.setex(key, self.ttl_s, raw)
                return
            except Exception:
                self._client = None
                self.backend = "memory（Redis 异常，降级）"
        with self._lock:
            self._memory[key] = (time.time() + self.ttl_s, raw)

    def peek(self, payload: Dict) -> bool:
        """只判断是否存在，不计入命中/未命中统计（用于避免重复计数）。"""
        key = self._key(payload)
        if self._client is not None:
            try:
                return self._client.exists(key) > 0
            except Exception:
                return False
        with self._lock:
            item = self._memory.get(key)
            return bool(item and item[0] >= time.time())

    def add_saved_tokens(self, tokens: int) -> None:
        self.saved_tokens += max(0, int(tokens))

    def stats(self) -> Dict:
        total = self.hits + self.misses
        return {
            "backend": self.backend, "namespace": self.namespace, "ttl_s": self.ttl_s,
            "hits": self.hits, "misses": self.misses, "total": total,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
            "saved_tokens": self.saved_tokens,
            "memory_keys": len(self._memory),
        }

    def reset(self) -> None:
        with self._lock:
            self._memory.clear()
        self.hits = self.misses = self.saved_tokens = 0

    def persist(self, path: Path) -> None:
        """内存缓存快照（Redis 场景主要用于留痕）。"""
        with self._lock:
            payload = {k: {"expire_at": v[0], "value": v[1]} for k, v in self._memory.items()}
        json_write(path, {"backend": self.backend, "stats": self.stats(), "items": payload})
