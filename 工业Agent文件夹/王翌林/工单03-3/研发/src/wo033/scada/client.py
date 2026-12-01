# -*- coding: utf-8 -*-
"""SCADA-LTS 统一客户端：认证、超时/重试/降级、原始响应留痕。"""
from __future__ import annotations

import asyncio
import time
from typing import Dict, List, Optional

import httpx

from ..common.config import CONFIG
from ..common.utils import jsonl_append, now_iso
from .mock_backend import MockScadaBackend

RAW_LOG = CONFIG.SCADA_DIR / "raw_responses.jsonl"
CALL_LOG = CONFIG.SCADA_DIR / "scada_calls.jsonl"


class RealScadaBackend:
    """Scada-LTS HTTP 后端（Basic Auth / Session Cookie）。"""

    backend = "REAL"

    def __init__(self) -> None:
        self.base = CONFIG.SCADA_URL.rstrip("/")
        self.timeout = CONFIG.SCADA_TIMEOUT_S
        self._client: Optional[httpx.AsyncClient] = None
        self.session_info: Dict = {}

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self.base, timeout=self.timeout,
                                             follow_redirects=True)
            await self.login()
        return self._client

    async def login(self) -> Dict:
        client = self._client or httpx.AsyncClient(base_url=self.base, timeout=self.timeout,
                                                   follow_redirects=True)
        self._client = client
        payloads = [
            {"username": CONFIG.SCADA_USER, "password": CONFIG.SCADA_PASSWORD},
        ]
        last_error = ""
        for payload in payloads:
            try:
                resp = await client.post("/api/login", json=payload)
                if resp.status_code >= 400:
                    resp = await client.post("/api/login", data=payload,
                                             auth=(CONFIG.SCADA_USER, CONFIG.SCADA_PASSWORD))
                self.session_info = {"status": resp.status_code,
                                     "cookies": list(client.cookies.keys()),
                                     "raw": resp.text[:300], "at": now_iso()}
                if resp.status_code < 400:
                    return self.session_info
                last_error = f"HTTP {resp.status_code}"
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
        raise RuntimeError(f"SCADA 登录失败: {last_error}")

    async def fetch_point(self, xid: str) -> Dict:
        client = await self._ensure_client()
        resp = await client.get(f"/api/point_value/{xid}")
        resp.raise_for_status()
        text = resp.text
        try:
            body = resp.json()
        except Exception:
            body = {"value": text.strip()}
        return {"status": "OK", "xid": xid, "value": body.get("value"),
                "unit": body.get("unit", ""), "quality": str(body.get("quality", "GOOD")).upper(),
                "timestamp": int(body.get("timestamp", time.time() * 1000)),
                "dataStatus": "REAL", "source": "Scada-LTS", "raw": text[:500]}

    async def fetch_active_alarms(self) -> Dict:
        client = await self._ensure_client()
        resp = await client.get("/api/alarms/active")
        resp.raise_for_status()
        try:
            body = resp.json()
        except Exception:
            body = {"data": []}
        alarms = body.get("data", body if isinstance(body, list) else [])
        return {"status": "OK", "data": alarms, "count": len(alarms),
                "dataStatus": "REAL", "source": "Scada-LTS", "raw": resp.text[:500]}

    def historical_snapshot(self, xid: str) -> Dict:
        return {"status": "UNAVAILABLE", "xid": xid, "value": None, "quality": "UNAVAILABLE",
                "dataStatus": "UNAVAILABLE", "source": "Scada-LTS",
                "timestamp": int(time.time() * 1000)}


class ScadaClient:
    """统一门面：认证 → 并发查询 → 超时重试 → 降级 → 日志。"""

    def __init__(self, mode: str = "auto", scenario: str = "err04_overheat",
                 timeout_s: Optional[float] = None, retries: Optional[int] = None,
                 backoff_ms: Optional[int] = None, persist_logs: bool = True) -> None:
        self.mode = "REAL" if (mode == "real" or (mode == "auto" and CONFIG.SCADA_URL)) else "MOCK"
        if self.mode == "REAL":
            self.backend = RealScadaBackend()
        else:
            self.backend = MockScadaBackend(scenario=scenario,
                                            timeout_s=timeout_s or CONFIG.SCADA_TIMEOUT_S)
        self.scenario = scenario
        self.timeout_s = timeout_s or CONFIG.SCADA_TIMEOUT_S
        self.retries = CONFIG.SCADA_RETRIES if retries is None else retries
        self.backoff_ms = CONFIG.SCADA_BACKOFF_MS if backoff_ms is None else backoff_ms
        self.persist_logs = persist_logs
        self.session: Dict = {}

    async def login(self) -> Dict:
        self.session = await self.backend.login()
        return self.session

    async def _fetch_one(self, xid: str, concurrency: int) -> Dict:
        started = time.perf_counter()
        attempts, errors = 0, []
        for attempt in range(self.retries + 1):
            attempts += 1
            try:
                raw = await asyncio.wait_for(self.backend.fetch_point(xid), timeout=self.timeout_s)
                elapsed = round((time.perf_counter() - started) * 1000, 2)
                if self.persist_logs:
                    jsonl_append(RAW_LOG, [{"at": now_iso(), "xid": xid, "attempt": attempts,
                                            "mode": self.mode, "raw": raw}])
                return {"xid": xid, "raw": raw, "attempts": attempts, "errors": errors,
                        "elapsed_ms": elapsed, "degraded": False, "concurrency": concurrency}
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
                if attempt < self.retries:
                    await asyncio.sleep((self.backoff_ms / 1000) * (2 ** attempt))
        fallback = self.backend.historical_snapshot(xid)
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        if self.persist_logs:
            jsonl_append(RAW_LOG, [{"at": now_iso(), "xid": xid, "attempt": attempts,
                                    "mode": self.mode, "raw": fallback, "fallback": True,
                                    "errors": errors}])
        return {"xid": xid, "raw": fallback, "attempts": attempts, "errors": errors,
                "elapsed_ms": elapsed, "degraded": True, "concurrency": concurrency}

    async def query_points(self, xids: List[str], concurrency: int = 8,
                           log_calls: bool = True) -> Dict:
        started = time.perf_counter()
        if not self.session:
            self.session = await self.login()
        sem = asyncio.Semaphore(max(1, concurrency))

        async def run(xid: str) -> Dict:
            async with sem:
                return await self._fetch_one(xid, concurrency)

        results = await asyncio.gather(*[run(xid) for xid in xids])
        wall_ms = round((time.perf_counter() - started) * 1000, 2)
        call = {
            "at": now_iso(), "tool": "scada_query_points", "mode": self.mode,
            "scenario": self.scenario, "xids": xids, "concurrency": concurrency,
            "point_count": len(xids), "wall_ms": wall_ms,
            "avg_point_ms": round(sum(r["elapsed_ms"] for r in results) / max(1, len(results)), 2),
            "degraded_points": sum(1 for r in results if r["degraded"]),
            "attempts": sum(r["attempts"] for r in results),
        }
        if log_calls and self.persist_logs:
            jsonl_append(CALL_LOG, [call])
        return {"points": results, "wall_ms": wall_ms, "concurrency": concurrency,
                "mode": self.mode, "degraded": any(r["degraded"] for r in results),
                "call": call, "session": {"dataStatus": self.session.get("dataStatus", "MOCK")}}

    async def query_active_alarms(self) -> Dict:
        started = time.perf_counter()
        if not self.session:
            self.session = await self.login()
        try:
            raw = await asyncio.wait_for(self.backend.fetch_active_alarms(), timeout=self.timeout_s)
            status = "OK"
        except Exception as exc:
            raw = {"status": "UNAVAILABLE", "data": [], "dataStatus": "UNAVAILABLE",
                   "error": f"{type(exc).__name__}: {exc}"}
            status = "DEGRADED"
        elapsed = round((time.perf_counter() - started) * 1000, 2)
        if self.persist_logs:
            jsonl_append(RAW_LOG, [{"at": now_iso(), "alarms": True, "mode": self.mode,
                                    "raw": raw}])
        return {"raw": raw, "status": status, "elapsed_ms": elapsed}
