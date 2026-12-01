"""语义缓存（工单03-2 任务5）：同配置版本 + 语义相似度≥阈值 + 关键实体一致 命中即返回，降本≥15%。"""
from __future__ import annotations

import json
import re

import numpy as np

from industrial_diag.config import settings
from industrial_diag.kb.embedder import get_embedder
from industrial_diag.storage import get_kv_store
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

_CACHE_KEY = "semcache:entries"

# 关键实体：故障码 / 备件号 / 规格型号——缓存命中必须一致，防止语义相近但实体不同的 query 串结果（安全相关）
_KEY_TOKEN_RE = re.compile(
    r"\b(ERR\d{2}|SF|BF|F\d{5}|A\.\d{3}|OC|OV|UV|OL|FF\d+R\d+KE\d|SP-[A-Z0-9-]+|"
    r"[A-Z]{2,}-\d+(?:-\d+)*|[A-Z]{2,}\d{2,}[A-Z0-9-]*|[A-Z]{1,4}\d{1,4})\b", re.I)


def _key_tokens(text: str) -> set[str]:
    return {m.group(0).upper() for m in _KEY_TOKEN_RE.finditer(text or "")}


class SemanticCache:
    def __init__(self, config_version: str, threshold: float = 0.97, ttl: int = 3600) -> None:
        self.config_version = config_version
        self.threshold = threshold
        self.ttl = ttl
        self.embedder = get_embedder()
        self.kv = get_kv_store()

    async def _load_entries(self) -> list[dict]:
        raw = await self.kv.get(_CACHE_KEY)
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except Exception:  # noqa: BLE001
                return []
        return raw or []

    async def _save_entries(self, entries: list[dict]) -> None:
        await self.kv.set(_CACHE_KEY, entries, ttl=self.ttl)

    async def lookup(self, query: str) -> tuple[dict | None, bool]:
        qvec = self.embedder.embed_query(query)
        q_keys = _key_tokens(query)
        entries = await self._load_entries()
        best, best_sim = None, 0.0
        for e in entries:
            if e.get("version") != self.config_version:
                continue
            # 关键实体一致性：当前 query 含故障码/备件号时，缓存 query 必须全部包含，否则拒绝命中
            e_keys = set(e.get("key_tokens", []))
            if q_keys and not q_keys.issubset(e_keys):
                continue
            v = np.asarray(e["vec"], dtype=np.float32)
            sim = float(np.dot(qvec, v) / (np.linalg.norm(qvec) * np.linalg.norm(v) + 1e-12))
            if sim > best_sim:
                best_sim, best = sim, e
        if best and best_sim >= self.threshold:
            logger.info("语义缓存命中 sim=%.3f keys=%s", best_sim, sorted(q_keys))
            return best["result"], True
        return None, False

    async def store(self, query: str, result: dict) -> None:
        entries = await self._load_entries()
        qvec = self.embedder.embed_query(query).tolist()
        entries.append({"query": query, "vec": qvec, "result": result,
                        "version": self.config_version, "key_tokens": sorted(_key_tokens(query))})
        if len(entries) > 500:
            entries = entries[-500:]
        await self._save_entries(entries)


def get_cache(config_version: str) -> SemanticCache:
    return SemanticCache(config_version,
                         threshold=settings.cost.get("semantic_cache_threshold", 0.97),
                         ttl=settings.cost.get("cache_ttl_seconds", 3600))
