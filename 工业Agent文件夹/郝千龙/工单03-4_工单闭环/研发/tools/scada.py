# -*- coding: utf-8 -*-
"""SCADA 实时数据工具（工单 03-3 任务 2）。

对接规范：Scada-LTS RESTful API（``/api/point_value/getValue/{xid}``、
``/api/events/search``），认证支持 HTTP Basic Auth。

工程治理链：超时 5s → 重试 2 次（指数退避）→ 降级（历史测点/标记不可用），
全过程记录调用日志；所有模拟数据必须标记 ``data_status=MOCK``，
禁止把 88℃ 等示例值伪装成现场实测数据。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Tuple

import httpx

# 核心电气测点（对应工单要求的四类测点 + 电机温度/报警）
MOCK_POINTS: Dict[str, Dict[str, Any]] = {
    "DP_INVERTER_01_DC_VOLT": {"value": 585.0, "unit": "V", "quality": "GOOD",
                               "ts": "2026-11-27T09:30:00", "threshold": [510, 580]},
    "DP_INVERTER_01_TEMP": {"value": 88.0, "unit": "℃", "quality": "GOOD",
                            "ts": "2026-11-27T09:30:00", "threshold": [0, 85]},
    "DP_INVERTER_01_OUT_FREQ": {"value": 0.0, "unit": "Hz", "quality": "GOOD",
                                "ts": "2026-11-27T09:30:00", "threshold": [0, 50]},
    "DP_INVERTER_01_CURRENT_U": {"value": 210.0, "unit": "A", "quality": "GOOD",
                                 "ts": "2026-11-27T09:30:00", "threshold": [0, 200]},
    "DP_INVERTER_01_CURRENT_V": {"value": 200.0, "unit": "A", "quality": "GOOD",
                                 "ts": "2026-11-27T09:30:00", "threshold": [0, 200]},
    "DP_INVERTER_01_CURRENT_W": {"value": 5.0, "unit": "A", "quality": "GOOD",
                                 "ts": "2026-11-27T09:30:00", "threshold": [0, 200]},
    "DP_MOTOR_TEMP": {"value": 115.0, "unit": "℃", "quality": "GOOD",
                      "ts": "2026-11-27T09:30:00", "threshold": [0, 105]},
}
MOCK_ALARMS = [
    {"event_id": "EVT-20261127-001", "code": "ERR04", "level": "HIGH",
     "message": "Hardware Overcurrent", "xid": "DP_INVERTER_01", "acknowledged": False,
     "ts": "2026-11-27T09:29:58"},
]


class ScadaClient:
    """SCADA 客户端：Mock 与真实 Scada-LTS 双模式。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.mode = cfg.get("mode", "mock")
        self.base_url = cfg.get("base_url", "http://127.0.0.1:18888").rstrip("/")
        self.timeout = float(cfg.get("timeout_seconds", 5))
        self.max_retries = int(cfg.get("max_retries", 2))
        auth = cfg.get("auth", {})
        self.auth = (auth.get("username", ""), auth.get("password", "")) if auth else None
        self.call_log: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    async def _request(self, path: str) -> Dict[str, Any]:
        """带超时/重试的 HTTP 调用；失败抛出异常由上层降级。"""
        last_error = None
        for attempt in range(self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.timeout, auth=self.auth) as client:
                    resp = await client.get(f"{self.base_url}{path}")
                    resp.raise_for_status()
                    data = resp.json()
                self._log(path, "OK", (time.perf_counter() - t0) * 1000, attempt)
                return data
            except Exception as exc:                     # noqa: BLE001
                last_error = exc
                self._log(path, "ERROR", (time.perf_counter() - t0) * 1000, attempt, str(exc))
                await asyncio.sleep(0.5 * (2 ** attempt))
        raise RuntimeError(f"SCADA 调用失败: {last_error}")

    def _log(self, path: str, status: str, ms: float, attempt: int, error: str = "") -> None:
        self.call_log.append({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "path": path, "status": status,
            "elapsed_ms": round(ms, 2), "attempt": attempt, "error": error,
        })

    # ------------------------------------------------------------------
    async def get_point(self, xid: str) -> Dict[str, Any]:
        """查询单个测点；异常时降级为"数据不可用"，降低证据等级。"""
        if self.mode == "mock":
            await asyncio.sleep(0.02)                    # 模拟网络时延
            point = MOCK_POINTS.get(xid)
            if not point:
                return {"xid": xid, "value": None, "quality": "BAD", "data_status": "MOCK",
                        "error": "测点不存在", "available": False}
            return {"xid": xid, "value": point["value"], "unit": point["unit"],
                    "quality": point["quality"], "ts": point["ts"],
                    "threshold": point["threshold"], "data_status": "MOCK", "available": True}
        try:
            data = await self._request(f"/api/point_value/getValue/{xid}")
            return {"xid": xid, "value": data.get("value"), "unit": data.get("unit", ""),
                    "quality": data.get("quality", "UNKNOWN"),
                    "ts": data.get("timestamp", ""), "data_status": "REAL", "available": True}
        except Exception as exc:                          # noqa: BLE001
            return {"xid": xid, "value": None, "quality": "BAD", "data_status": "UNAVAILABLE",
                    "error": str(exc), "available": False}

    async def get_points(self, xids: List[str], concurrency: int = 6) -> Dict[str, Any]:
        """并发查询多个测点，记录并发度与总耗时。"""
        sem = asyncio.Semaphore(concurrency)

        async def _one(xid: str) -> Tuple[str, Dict[str, Any]]:
            async with sem:
                return xid, await self.get_point(xid)

        t0 = time.perf_counter()
        pairs = await asyncio.gather(*(_one(x) for x in xids))
        elapsed = (time.perf_counter() - t0) * 1000
        points = dict(pairs)
        return {
            "points": points,
            "concurrency": concurrency,
            "elapsed_ms": round(elapsed, 2),
            "available": sum(1 for p in points.values() if p.get("available")),
            "degraded": any(not p.get("available") for p in points.values()),
        }

    async def get_active_alarms(self, level: str | None = None) -> Dict[str, Any]:
        """查询活跃告警；异常时返回空集合并标记不可用，绝不编造告警。"""
        if self.mode == "mock":
            alarms = [a for a in MOCK_ALARMS if level is None or a["level"] == level]
            return {"alarms": alarms, "data_status": "MOCK", "available": True}
        try:
            path = "/api/events/search?acknowledged=false"
            if level:
                path += f"&alarmLevel={level}"
            data = await self._request(path)
            return {"alarms": data.get("items", data if isinstance(data, list) else []),
                    "data_status": "REAL", "available": True}
        except Exception as exc:                          # noqa: BLE001
            return {"alarms": [], "data_status": "UNAVAILABLE", "available": False,
                    "error": str(exc)}

    def log_stats(self) -> Dict[str, Any]:
        errors = sum(1 for row in self.call_log if row["status"] == "ERROR")
        return {"calls": len(self.call_log), "errors": errors,
                "mode": self.mode, "timeout_seconds": self.timeout}
