# -*- coding: utf-8 -*-
"""两级缓存：Prompt 前缀缓存 + 语义缓存（相似 Query 复用诊断结果）。

* Prompt 前缀缓存：系统提示 + Few-shot 的压缩结果按内容哈希缓存，跨请求复用；
* 语义缓存：Query 归一化后做字符二元组哈希向量，余弦相似度 >= 阈值且 TTL 内
  才复用完整诊断结果；命中时 ``cache_hit=true`` 并记录节省 Token；
* Redis 可用时走 Redis（key 前缀 wo033:），否则使用进程内 TTL 字典（同语义降级）。
"""
from __future__ import annotations

import hashlib
import math
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

from .config import CONFIG
from .utils import count_tokens, sha1_text

try:
    import redis as _redis
except Exception:  # pragma: no cover
    _redis = None


class PrefixCache:
    """Prompt 固定前缀缓存（不随设备/Query 变化）。"""

    def __init__(self) -> None:
        self._store: Dict[str, Dict] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.saved_tokens = 0

    def get_or_build(self, prefix: str, builder) -> Dict:
        key = sha1_text(prefix)
        with self._lock:
            if key in self._store:
                self.hits += 1
                self.saved_tokens += self._store[key]["tokens"]
                return {**self._store[key], "hit": True}
            self.misses += 1
        result = builder()
        result["key"] = key
        result.setdefault("tokens", count_tokens(result.get("text", "")))
        with self._lock:
            self._store[key] = result
        return {**result, "hit": False}

    def stats(self) -> Dict:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0,
                "saved_tokens": self.saved_tokens, "entries": len(self._store)}


class SemanticCache:
    """基于余弦相似度 + TTL 的诊断结果缓存。"""

    def __init__(self, threshold: float = 0.93, ttl_s: int = 3600,
                 namespace: str = "semantic") -> None:
        self.threshold = threshold
        self.ttl_s = ttl_s
        self.namespace = namespace
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.saved_tokens = 0
        self._entries: List[Dict] = []
        self.redis = None
        if CONFIG.REDIS_URL and _redis is not None:
            try:
                self.redis = _redis.Redis.from_url(CONFIG.REDIS_URL, decode_responses=True)
                self.redis.ping()
            except Exception:
                self.redis = None

    @staticmethod
    def _vector(text: str, dim: int = 256) -> List[float]:
        vec = [0.0] * dim
        compact = re.sub(r"\s+", "", text or "")
        for n in (1, 2):
            for i in range(max(1, len(compact) - n + 1)):
                gram = compact[i:i + n]
                idx = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16) % dim
                vec[idx] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    @staticmethod
    def _cosine(a: List[float], b: List[float]) -> float:
        return sum(x * y for x, y in zip(a, b))

    def get(self, query: str, namespace: str = "") -> Optional[Dict]:
        ns = namespace or self.namespace
        vec = self._vector(query)
        now = time.time()
        with self._lock:
            self._entries = [e for e in self._entries if e["expire_at"] > now]
            best, best_score = None, 0.0
            for entry in self._entries:
                if entry["namespace"] != ns:
                    continue
                score = self._cosine(vec, entry["vector"])
                if score > best_score:
                    best, best_score = entry, score
            if best and best_score >= self.threshold:
                self.hits += 1
                self.saved_tokens += best.get("tokens", 0)
                return {**best["value"], "cache_hit": True,
                        "cache_similarity": round(best_score, 4), "cache_kind": "semantic"}
            self.misses += 1
            return None

    def set(self, query: str, value: Dict, namespace: str = "",
            tokens: int = 0, ttl_s: Optional[int] = None) -> None:
        ns = namespace or self.namespace
        entry = {"query": query, "namespace": ns, "vector": self._vector(query),
                 "value": value, "tokens": tokens,
                 "expire_at": time.time() + (ttl_s or self.ttl_s)}
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > 512:
                self._entries = self._entries[-512:]
        if self.redis is not None:  # pragma: no cover
            try:
                import json
                self.redis.setex(f"wo033:{ns}:{sha1_text(query)}", ttl_s or self.ttl_s,
                                 json.dumps({"query": query, "value": value}, ensure_ascii=False))
            except Exception:
                pass

    def stats(self) -> Dict:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0,
                "saved_tokens": self.saved_tokens, "entries": len(self._entries),
                "backend": "redis+memory" if self.redis else "memory-ttl",
                "threshold": self.threshold, "ttl_s": self.ttl_s}

    def clear(self) -> None:
        with self._lock:
            self._entries = []
        self.hits = self.misses = self.saved_tokens = 0


class CacheManager:
    """组合缓存门面，供 Agent 与评测复用。"""

    def __init__(self, prefix: Optional[PrefixCache] = None,
                 semantic: Optional[SemanticCache] = None) -> None:
        self.prefix = prefix or PrefixCache()
        self.semantic = semantic or SemanticCache()

    def get_diagnosis(self, query: str, namespace: str = "") -> Optional[Dict]:
        return self.semantic.get(query, namespace)

    def put_diagnosis(self, query: str, value: Dict, namespace: str = "",
                      tokens: int = 0) -> None:
        self.semantic.set(query, value, namespace, tokens)

    def stats(self) -> Dict:
        return {"prefix": self.prefix.stats(), "semantic": self.semantic.stats()}

    @staticmethod
    def estimate_saved_cost(saved_tokens: int) -> float:
        return round(saved_tokens / 1000 * CONFIG.COST_PER_1K["input"], 6)
