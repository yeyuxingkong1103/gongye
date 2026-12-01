# -*- coding: utf-8 -*-
"""查询缓存：TTL 10min + 知识库版本失效。"""
import time, hashlib


class QueryCache:
    def __init__(self, ttl_s=600, version="v1"):
        self.ttl, self.version, self.store = ttl_s, version, {}
        self.hits = 0

    def _key(self, q, k):
        return hashlib.md5(f"{self.version}|{q}|{k}".encode()).hexdigest()

    def get(self, q, k):
        key = self._key(q, k)
        item = self.store.get(key)
        if item and item["exp"] > time.time():
            self.hits += 1
            return item["value"]
        return None

    def put(self, q, k, value):
        self.store[self._key(q, k)] = {"value": value, "exp": time.time() + self.ttl}

    def invalidate(self):
        self.store.clear()

    def set_version(self, v):
        self.version = v
        self.store.clear()

    def stats(self, total):
        return {"queries": total, "hits": self.hits,
                "hit_rate": round(self.hits / max(1, total) * 100, 1)}
