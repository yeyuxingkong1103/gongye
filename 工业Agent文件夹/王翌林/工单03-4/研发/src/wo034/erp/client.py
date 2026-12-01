# -*- coding: utf-8 -*-
"""ERP 客户端：async 并发查询、超时、有限重试、Fallback「库存未知」。

工程红线：任何维度查询最终失败时返回 ``stock_data_status=UNKNOWN`` 且
``allow_dispatch=False``，绝不以「默认库存充足」继续派工。
"""
from __future__ import annotations

import asyncio
import time
from typing import Dict, List, Optional

from ..common.config import CONFIG, site_code
from ..common.errors import WoError
from ..common.storage.redis_store import RedisStore
from ..common.utils import now_iso
from .metrics import LatencyRecorder
from .mock_backend import ASPECTS, ErpMockBackend

CONTRACT_VERSION = "erp-spare-contract-1.0.0"


class ErpClient:
    """备件库存查询客户端（本地 Mock / 可替换为真实 ERP HTTP 调用）。"""

    def __init__(self, backend: Optional[ErpMockBackend] = None,
                 cache: Optional[RedisStore] = None,
                 metrics: Optional[LatencyRecorder] = None,
                 timeout_s: Optional[float] = None,
                 retries: Optional[int] = None) -> None:
        self.backend = backend or ErpMockBackend()
        self.cache = cache
        self.metrics = metrics or LatencyRecorder("erp_inventory")
        self.timeout_s = CONFIG.ERP_TIMEOUT_S if timeout_s is None else timeout_s
        self.retries = CONFIG.ERP_RETRIES if retries is None else retries
        self.contract_version = CONTRACT_VERSION

    def _cache_key(self, part_no: str, site: str) -> str:
        return f"erp:{self.contract_version}:{part_no}:{site_code(site)}"

    async def _aspect(self, part_no: str, site: str, aspect: str) -> Dict:
        last_exc: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                return await asyncio.wait_for(
                    self.backend.query_aspect(part_no, site, aspect),
                    timeout=self.timeout_s)
            except Exception as exc:  # 超时或上游异常
                last_exc = exc
                if attempt < self.retries:
                    await asyncio.sleep(CONFIG.ERP_BACKOFF_MS * (2 ** attempt) / 1000.0)
        raise last_exc or RuntimeError("ERP 未知错误")

    async def query_part(self, part_no: str, site_id: str) -> Dict:
        key = self._cache_key(part_no, site_id)
        if self.cache is not None:
            cached = self.cache.get(key)
            if cached:
                return {**cached, "cache": "HIT", "queried_at": now_iso()}
        started = time.perf_counter()
        errors: List[str] = []
        results: List[Dict] = []
        async with asyncio.Semaphore(CONFIG.ERP_MAX_CONCURRENCY):
            gathered = await asyncio.gather(
                *(self._aspect(part_no, site_id, aspect) for aspect in ASPECTS),
                return_exceptions=True)
        for aspect, item in zip(ASPECTS, gathered):
            if isinstance(item, Exception):
                errors.append(f"{aspect}:{type(item).__name__}:{str(item)[:80]}")
            else:
                results.append(item)
        latency_ms = (time.perf_counter() - started) * 1000
        if errors or not results:
            self.metrics.record(latency_ms, "FALLBACK", concurrency=len(ASPECTS))
            return self._fallback(part_no, site_id, errors, latency_ms)
        base = results[0]
        if not base.get("found"):
            self.metrics.record(latency_ms, "OK", concurrency=len(ASPECTS))
            return {"part_no": part_no, "site_id": site_id, "found": False,
                    "stock_status": "NOT_FOUND", "stock_data_status": "MOCK",
                    "local_stock": None, "safety_stock": None, "is_shortage": None,
                    "bin_location": None, "cross_warehouse": [], "allow_dispatch": False,
                    "source": "ERP-MOCK", "contract_version": self.contract_version,
                    "queried_at": now_iso(), "latency_ms": round(latency_ms, 2)}
        result = {
            "part_no": part_no, "site_id": site_id, "found": True,
            "name": base.get("name"), "model": base.get("model"), "unit": base.get("unit"),
            "abc_class": base.get("abc_class"),
            "local_stock": base.get("local_stock"),
            "safety_stock": base.get("safety_stock"),
            "bin_location": base.get("bin_location"),
            "cross_warehouse": base.get("cross_warehouse", []),
            "eta_days": base.get("eta_days"),
            "stock_data_status": "MOCK",
            "data_status": "MOCK",
            "source": "ERP-MOCK",
            "contract_version": self.contract_version,
            "queried_at": base.get("fetched_at") or now_iso(),
            "latency_ms": round(latency_ms, 2),
            "concurrency": len(ASPECTS),
            "allow_dispatch": True,
        }
        self.metrics.record(latency_ms, "OK", concurrency=len(ASPECTS))
        if self.cache is not None:
            self.cache.set(key, result, CONFIG.ERP_CACHE_TTL_S)
        return result

    def _fallback(self, part_no: str, site_id: str, errors: List[str],
                  latency_ms: float) -> Dict:
        return {
            "part_no": part_no, "site_id": site_id, "found": None,
            "local_stock": None, "safety_stock": None, "is_shortage": None,
            "bin_location": None, "cross_warehouse": [], "eta_days": None,
            "stock_status": "UNKNOWN", "stock_data_status": "UNKNOWN",
            "data_status": "UNKNOWN", "allow_dispatch": False,
            "block_reason": "ERP 接口异常，库存状态未知，禁止自动派工",
            "source": "ERP-MOCK", "contract_version": self.contract_version,
            "queried_at": now_iso(), "latency_ms": round(latency_ms, 2),
            "concurrency": len(ASPECTS), "errors": errors[:5],
        }

    async def query_many(self, parts: List[str], site_id: str) -> List[Dict]:
        return list(await asyncio.gather(
            *(self.query_part(part, site_id) for part in parts)))

    def invalidate_cache(self) -> int:
        if self.cache is None:
            return 0
        return self.cache.invalidate_prefix(f"erp:{self.contract_version}:")

    def stats(self) -> Dict:
        return {"contract_version": self.contract_version,
                "timeout_s": self.timeout_s, "retries": self.retries,
                "max_concurrency": CONFIG.ERP_MAX_CONCURRENCY,
                "metrics": self.metrics.snapshot()}


def tool_error(exc: Exception) -> Dict:
    """把任意异常映射为结构化错误（工具层返回，不抛堆栈）。"""
    if isinstance(exc, WoError):
        return exc.to_dict()
    return {"code": "INTERNAL_ERROR", "message": str(exc)[:200], "details": {},
            "retryable": False}
