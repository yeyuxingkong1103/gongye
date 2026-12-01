# -*- coding: utf-8 -*-
"""语义缓存（工单 03-3 任务 7：相似 Query 复用检索结果）。

与精确缓存的分工
----------------
* 精确缓存（``TTLCache``）：键为 Query 哈希，命中要求字面完全一致；
* 语义缓存（本类）：键为 Query 的字符 n-gram 向量，余弦相似度 ≥ 阈值即复用，
  覆盖"变频器报04" / "变频器报04故障" 这类近义改写。

为什么不用 BGE 向量
-------------------
实测本机 CPU 上 BGE query 编码约 65ms，与一次完整检索（75ms）同量级，
"为省检索而先花一次编码"是负收益。这里改用 512 维字符 bigram 哈希向量
（编码 <1ms），配合**实体签名**（故障码/站号/备件号）防止跨故障码误复用。
局限：只能覆盖字面相近的改写，深层同义（如"发烫"vs"温度高"）仍需 BGE，
已在报告中如实标注。

工程约束：阈值默认 0.82、TTL 600s、容量 256；配置版本变化即失效。
"""

from __future__ import annotations

import re
import threading
import time
import zlib
from typing import Any, Dict, List, Optional

import numpy as np

# 实体签名：故障码/站号/设备号不同时禁止语义复用，避免"报04"复用"报05"结果
_ENTITY = re.compile(r"ERR\s*(\d{2})|(?:报|跳|码)\s*(\d{2})|SP-[A-Z0-9\-]+|"
                     r"DP_[A-Z0-9_]+|KM\d+|(?:BF|SF)", re.I)
_SPACE = re.compile(r"\s+")


class SemanticCache:
    """基于字符 n-gram 哈希的语义缓存（进程内实现，零模型依赖）。"""

    def __init__(self, embedder=None, threshold: float = 0.82, ttl_seconds: int = 600,
                 max_items: int = 256, version: str = "v1", dim: int = 512) -> None:
        # embedder 参数保留用于接口兼容；当前实现不依赖模型，保证 <1ms
        self.embedder = embedder
        self.threshold = float(threshold)
        self.ttl = int(ttl_seconds)
        self.max_items = int(max_items)
        self.version = version
        self.dim = int(dim)
        self._items: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.similarities: List[float] = []

    # ------------------------------------------------------------------
    def _encode(self, query: str) -> np.ndarray:
        """字符 bigram + unigram 哈希到定长向量，并做 L2 归一化。"""
        text = _SPACE.sub("", query)
        vec = np.zeros(self.dim, dtype=np.float32)
        for i in range(max(0, len(text) - 1)):
            vec[zlib.crc32(text[i:i + 2].encode("utf-8")) % self.dim] += 1.0
        for char in text:
            vec[zlib.crc32(char.encode("utf-8")) % self.dim] += 0.5
        norm = float(np.linalg.norm(vec)) or 1.0
        return vec / norm

    @staticmethod
    def _signature(query: str) -> str:
        """抽取实体签名（故障码等）；签名不同直接判定不可复用。"""
        parts = []
        for match in _ENTITY.finditer(query.upper()):
            err_code, plain_code = match.group(1), match.group(2)
            if err_code:
                parts.append(f"ERR:{err_code}")
            elif plain_code:
                parts.append(f"CODE:{plain_code}")       # 报04 / 跳04 视为同一码
            else:
                parts.append(match.group(0))
        return "|".join(sorted(parts))

    def get(self, query: str) -> Optional[Dict[str, Any]]:
        """返回 ``{value, similarity}``；未达阈值或实体不一致返回 None。"""
        vec = self._encode(query)
        signature = self._signature(query)
        now = time.time()
        best, best_sim = None, -1.0
        with self._lock:
            self._items = [it for it in self._items if now - it["ts"] <= self.ttl]
            for item in self._items:
                if item["signature"] != signature:
                    continue
                sim = float(np.dot(vec, item["vec"]))
                if sim > best_sim:
                    best, best_sim = item, sim
        if best is not None and best_sim >= self.threshold:
            self.hits += 1
            self.similarities.append(round(best_sim, 4))
            return {"value": best["value"], "similarity": round(best_sim, 4)}
        self.misses += 1
        return None

    def set(self, query: str, value: Any) -> None:
        """写入缓存；容量超限时淘汰最旧条目。"""
        vec = self._encode(query)
        with self._lock:
            self._items.append({"query": query, "vec": vec, "value": value,
                                "signature": self._signature(query),
                                "ts": time.time()})
            if len(self._items) > self.max_items:
                self._items = self._items[-self.max_items:]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def stats(self) -> Dict[str, Any]:
        total = self.hits + self.misses
        return {
            "backend": "memory(char-ngram)", "threshold": self.threshold,
            "ttl_seconds": self.ttl, "size": len(self._items),
            "hits": self.hits, "misses": self.misses,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
            "avg_similarity": round(float(np.mean(self.similarities)), 4)
            if self.similarities else 0.0,
            "version": self.version,
        }
