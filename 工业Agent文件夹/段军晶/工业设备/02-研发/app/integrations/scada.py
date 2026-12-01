# -*- coding: utf-8 -*-
"""
SCADA 实时数据工具（对应工单 03-3 任务 2）
--------------------------------------------
- 对接 Scada-LTS RESTful API：GET /api/point_value/getValue/{xid}
                              GET /api/events/search?acknowledged=false
- Mock 模式返回带 data_status=MOCK 的模拟测点，严格区分"真实数据/模拟数据/历史知识"。
- 异常治理：超时 5s → 重试 ≤2（指数退避）→ 降级（使用缓存并标记 DEGRADED）。
- 异步并发查询多测点，记录并发度与耗时；每次调用保留原始响应与日志。
"""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import HybridCache, JsonLite

# 核心电气测点定义（与工单要求的三相电流/母线电压/输出频率/IGBT 温度/电机温度一致）
POINT_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "DP_INVERTER_01_DC_VOLT": {"name": "1号变频器直流母线电压", "unit": "V", "base": 540.0, "jitter": 8.0},
    "DP_INVERTER_01_TEMP": {"name": "1号变频器IGBT散热温度", "unit": "℃", "base": 88.0, "jitter": 3.0},
    "DP_INVERTER_01_FREQ": {"name": "1号变频器输出频率", "unit": "Hz", "base": 42.5, "jitter": 1.5},
    "DP_INVERTER_01_CURRENT_A": {"name": "1号变频器A相电流", "unit": "A", "base": 86.0, "jitter": 6.0},
    "DP_INVERTER_01_CURRENT_B": {"name": "1号变频器B相电流", "unit": "A", "base": 84.0, "jitter": 6.0},
    "DP_INVERTER_01_CURRENT_C": {"name": "1号变频器C相电流", "unit": "A", "base": 103.0, "jitter": 7.0},
    "DP_MOTOR_01_TEMP": {"name": "主起升电机绕组温度", "unit": "℃", "base": 115.0, "jitter": 4.0},
}

# 系统级阈值（来源：周点检表 + 补充案例 51 预防措施），用于与知识库阈值交叉校验
SYSTEM_THRESHOLDS: Dict[str, Dict[str, Any]] = {
    "dc_voltage": {"min": 510.0, "max": 580.0, "unit": "V", "source": "周点检表.md#直流母线电压"},
    "igbt_temp": {"max": 85.0, "unit": "℃", "source": "补充案例-主起升变频器ERR04.md#预防措施"},
    "motor_temp": {"max": 110.0, "unit": "℃", "source": "日点检表.md#电机温度"},
    "phase_current_imbalance": {"max": 10.0, "unit": "%", "source": "50个故障案例库.md#案例03"},
    "cabinet_temp": {"max": 45.0, "unit": "℃", "source": "周点检表.md#柜内温度"},
}


@dataclass
class PointReading:
    """单个测点读数，含质量位与数据性质标记。"""

    xid: str
    name: str
    value: Optional[float]
    unit: str
    quality: str = "GOOD"
    data_status: str = "MOCK"      # REAL / MOCK / DEGRADED / UNAVAILABLE
    timestamp: str = ""
    latency_ms: float = 0.0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()


class ScadaClient:
    """SCADA 客户端：优先真实 API，未配置时使用可复现的 Mock 数据。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.cache = HybridCache("scada")
        self.calls: List[Dict[str, Any]] = []
        self._last_good: Dict[str, PointReading] = {}

    async def query_points(self, xids: List[str], allow_fallback: bool = True) -> Dict[str, Any]:
        """并发查询多个测点；任一测点失败不影响其他测点。"""
        started = time.perf_counter()
        semaphore = asyncio.Semaphore(6)

        async def one(xid: str) -> PointReading:
            async with semaphore:
                return await self._query_point(xid, allow_fallback)

        readings = await asyncio.gather(*(one(x) for x in xids))
        elapsed = (time.perf_counter() - started) * 1000
        return {
            "points": [r.to_dict() for r in readings],
            "concurrency": min(6, len(xids)),
            "elapsed_ms": round(elapsed, 1),
            "source": "Scada-LTS Mock" if self.settings.scada_mode != "real" else "Scada-LTS API",
            "data_status": self._overall_status(readings),
        }

    async def _query_point(self, xid: str, allow_fallback: bool) -> PointReading:
        for attempt in range(self.settings.scada_retries + 1):
            try:
                if self.settings.scada_mode == "real":
                    reading = await asyncio.wait_for(self._query_real(xid),
                                                     timeout=self.settings.scada_timeout)
                else:
                    reading = await asyncio.wait_for(self._query_mock(xid),
                                                     timeout=self.settings.scada_timeout)
                self._last_good[xid] = reading
                self.cache.set(f"point:{xid}", reading.to_dict(), ttl=60)
                self._log(xid, reading, attempt)
                return reading
            except Exception as exc:  # noqa: BLE001 - 统一进入降级链
                if attempt < self.settings.scada_retries:
                    await asyncio.sleep(0.1 * (2 ** attempt))
                    continue
                cached = self.cache.get(f"point:{xid}")
                if allow_fallback and cached:
                    reading = PointReading(**{**cached, "data_status": "DEGRADED",
                                              "quality": "STALE",
                                              "error": f"{type(exc).__name__}"})
                    reading.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
                    self._log(xid, reading, attempt)
                    return reading
                return PointReading(xid=xid, name=POINT_DEFINITIONS.get(xid, {}).get("name", xid),
                                    value=None, unit=POINT_DEFINITIONS.get(xid, {}).get("unit", ""),
                                    quality="BAD", data_status="UNAVAILABLE",
                                    timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
                                    error=f"{type(exc).__name__}: 数据不可用")
        raise RuntimeError("unreachable")

    async def _query_mock(self, xid: str) -> PointReading:
        """可复现的模拟读数：围绕基线波动，明确标记 MOCK。"""
        await asyncio.sleep(0.01)
        definition = POINT_DEFINITIONS.get(xid)
        if not definition:
            raise KeyError(f"未知测点 {xid}")
        random.seed(f"{xid}-{time.strftime('%Y%m%d%H')}")
        value = round(definition["base"] + random.uniform(-definition["jitter"], definition["jitter"]), 1)
        return PointReading(xid=xid, name=definition["name"], value=value,
                            unit=definition["unit"], quality="GOOD", data_status="MOCK",
                            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"))

    async def _query_real(self, xid: str) -> PointReading:
        """真实 Scada-LTS 调用：Basic Auth + getValue/{xid}。"""
        import httpx

        url = f"{self.settings.scada_base_url.rstrip('/')}/api/point_value/getValue/{xid}"
        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=self.settings.scada_timeout,
                                     auth=(self.settings.scada_username,
                                           self.settings.scada_password)) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json()
        definition = POINT_DEFINITIONS.get(xid, {})
        value = payload.get("value")
        return PointReading(xid=xid, name=definition.get("name", xid),
                            value=float(value) if value is not None else None,
                            unit=definition.get("unit", ""), quality="GOOD",
                            data_status="REAL", timestamp=str(payload.get("timestamp", "")),
                            latency_ms=round((time.perf_counter() - started) * 1000, 1))

    async def get_active_alarms(self) -> Dict[str, Any]:
        """查询活跃告警；Mock 模式返回 ERR04，便于联动黑话转写与图谱定位。"""
        if self.settings.scada_mode == "real":
            try:
                import httpx

                url = f"{self.settings.scada_base_url.rstrip('/')}/api/events/search"
                async with httpx.AsyncClient(timeout=self.settings.scada_timeout,
                                             auth=(self.settings.scada_username,
                                                   self.settings.scada_password)) as client:
                    resp = await client.get(url, params={"acknowledged": "false"})
                    resp.raise_for_status()
                    return {"alarms": resp.json(), "data_status": "REAL"}
            except Exception as exc:  # noqa: BLE001
                return {"alarms": [], "data_status": "UNAVAILABLE", "error": str(exc)}
        return {
            "alarms": [{
                "event_id": "EVT-MOCK-0001", "alarm_level": "CRITICAL",
                "xid": "DP_INVERTER_01_TEMP", "code": "ERR04",
                "message": "1号变频器加速过电流 / IGBT 温度 88℃ 越限",
                "acknowledged": False, "occurred_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "data_status": "MOCK",
            }],
            "data_status": "MOCK",
            "source": "Scada-LTS Mock",
        }

    @staticmethod
    def _overall_status(readings: List[PointReading]) -> str:
        statuses = {r.data_status for r in readings}
        if statuses == {"REAL"}:
            return "REAL"
        if "UNAVAILABLE" in statuses:
            return "DEGRADED"
        if "DEGRADED" in statuses:
            return "DEGRADED"
        return "MOCK"

    def cross_check(self, points: List[Dict[str, Any]]) -> Dict[str, Any]:
        """现场参数与点检标准交叉校验，输出越限项与证据等级。"""
        by_xid = {p["xid"]: p for p in points}
        checks: List[Dict[str, Any]] = []
        dc = by_xid.get("DP_INVERTER_01_DC_VOLT")
        if dc and dc.get("value") is not None:
            rule = SYSTEM_THRESHOLDS["dc_voltage"]
            ok = rule["min"] <= dc["value"] <= rule["max"]
            checks.append({"metric": "dc_voltage", "value": dc["value"], "unit": dc["unit"],
                           "expected": f"{rule['min']}~{rule['max']}", "passed": ok,
                           "source": rule["source"]})
        temp = by_xid.get("DP_INVERTER_01_TEMP")
        if temp and temp.get("value") is not None:
            rule = SYSTEM_THRESHOLDS["igbt_temp"]
            checks.append({"metric": "igbt_temp", "value": temp["value"], "unit": temp["unit"],
                           "expected": f"≤{rule['max']}", "passed": temp["value"] <= rule["max"],
                           "source": rule["source"]})
        motor = by_xid.get("DP_MOTOR_01_TEMP")
        if motor and motor.get("value") is not None:
            rule = SYSTEM_THRESHOLDS["motor_temp"]
            checks.append({"metric": "motor_temp", "value": motor["value"], "unit": motor["unit"],
                           "expected": f"≤{rule['max']}", "passed": motor["value"] <= rule["max"],
                           "source": rule["source"]})
        currents = [by_xid.get(k, {}).get("value") for k in
                    ("DP_INVERTER_01_CURRENT_A", "DP_INVERTER_01_CURRENT_B", "DP_INVERTER_01_CURRENT_C")]
        if all(v is not None for v in currents):
            avg = sum(currents) / 3
            imbalance = max(abs(v - avg) / avg * 100 for v in currents) if avg else 0
            rule = SYSTEM_THRESHOLDS["phase_current_imbalance"]
            checks.append({"metric": "phase_current_imbalance", "value": round(imbalance, 1),
                           "unit": "%", "expected": f"≤{rule['max']}",
                           "passed": imbalance <= rule["max"], "source": rule["source"]})
        failed = [c for c in checks if not c["passed"]]
        return {
            "checks": checks, "failed_count": len(failed),
            "anomalies": failed,
            "evidence_level": "HIGH" if checks and not failed else ("MEDIUM" if checks else "LOW"),
        }

    def _log(self, xid: str, reading: PointReading, attempt: int) -> None:
        self.calls.append({"xid": xid, "value": reading.value, "quality": reading.quality,
                           "data_status": reading.data_status, "attempt": attempt,
                           "timestamp": reading.timestamp})
        if len(self.calls) > 500:
            self.calls = self.calls[-500:]
        JsonLite.append_jsonl(self.settings.runtime_dir / "logs" / "scada_calls.jsonl", self.calls[-1])

    def health(self) -> Dict[str, Any]:
        return {"mode": self.settings.scada_mode, "timeout_s": self.settings.scada_timeout,
                "retries": self.settings.scada_retries, "point_count": len(POINT_DEFINITIONS),
                "calls": len(self.calls), "data_status": "MOCK" if self.settings.scada_mode != "real" else "REAL"}
