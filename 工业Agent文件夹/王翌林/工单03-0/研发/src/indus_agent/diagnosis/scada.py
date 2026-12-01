# -*- coding: utf-8 -*-
"""任务2：SCADA 实时测点与告警联动（超时→重试→降级）。

红线：
1. 绝不编造实时数据。真实接口不可用时使用 Mock 数据，但必须标记 data_status=MOCK；
2. 调用链：超时 5s → 重试 ≤2（指数退避）→ 降级（历史值/标记不可用并降低证据等级）；
3. 全部异步并发查询多测点，记录并发度与耗时。
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import httpx

from ..common.config import CONFIG

MOCK_BY_PATTERN = [
    ("MOTOR_01_CURRENT_U", 210.0), ("MOTOR_01_CURRENT_V", 205.0),
    ("MOTOR_01_CURRENT_W", 208.0), ("INVERTER_01_TEMP", 92.0),
    ("SERVO_01_TEMP", 66.0), ("BEARING_TEMP", 58.0),
    ("CURRENT_U", 410.0), ("CURRENT_V", 395.0), ("CURRENT_W", 402.0),
    ("DC_VOLT", 512.0), ("FREQ", 0.0), ("VIBRATION", 2.1), ("CAB_TEMP", 41.0),
    ("24V", 24.1), ("LOAD", 35.0),
]


def _mock_value(xid: str) -> float:
    for key, val in MOCK_BY_PATTERN:
        if key in xid.upper():
            return val
    return 0.0


@dataclass
class ScadaPoint:
    xid: str
    value: Optional[float]
    unit: str = ""
    quality: str = "GOOD"
    timestamp: str = ""
    data_status: str = "MOCK"   # REAL / MOCK / UNAVAILABLE
    source: str = "Scada-LTS(mock)"
    error: Optional[str] = None

    def to_dict(self) -> Dict:
        return {"xid": self.xid, "value": self.value, "unit": self.unit,
                "quality": self.quality, "timestamp": self.timestamp,
                "data_status": self.data_status, "source": self.source, "error": self.error}


class ScadaClient:
    """Scada-LTS 客户端（异步 + 降级）。"""

    def __init__(self, mode: str = CONFIG.SCADA_MODE) -> None:
        self.mode = mode
        self.points_meta = json.loads((CONFIG.INTEGRATION_DIR / "scada_points.json").read_text(encoding="utf-8"))
        self._real_ok: Optional[bool] = None
        self._client: Optional[httpx.AsyncClient] = None
        self.logs: List[Dict] = []

    def _meta(self, xid: str) -> Dict:
        for p in self.points_meta["points"]:
            if p["xid"] == xid:
                return p
        return {"xid": xid, "unit": "", "default_quality": "GOOD"}

    async def _client_get(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=CONFIG.SCADA_BASE_URL, timeout=CONFIG.SCADA_TIMEOUT_S,
                                             follow_redirects=True)
            r = await self._client.post("/login.htm", data={"username": CONFIG.SCADA_USER,
                                                            "password": CONFIG.SCADA_PASSWORD})
            r.raise_for_status()
        return self._client

    async def _real_point(self, xid: str) -> ScadaPoint:
        client = await self._client_get()
        r = await client.get(f"/api/point_value/getValue/{xid}")
        r.raise_for_status()
        data = r.json()
        value = data.get("value") if isinstance(data, dict) else data
        meta = self._meta(xid)
        return ScadaPoint(xid=xid, value=float(value), unit=meta.get("unit", ""),
                          quality=meta.get("default_quality", "GOOD"),
                          timestamp=datetime.now().isoformat(timespec="seconds"),
                          data_status="REAL", source="Scada-LTS HTTP API")

    def _mock_point(self, xid: str) -> ScadaPoint:
        meta = self._meta(xid)
        return ScadaPoint(xid=xid, value=_mock_value(xid), unit=meta.get("unit", ""),
                          quality="GOOD", timestamp=datetime.now().isoformat(timespec="seconds"),
                          data_status="MOCK", source="Scada-LTS(mock)")

    async def get_point(self, xid: str) -> ScadaPoint:
        if self.mode == "mock" or self._real_ok is False:
            return self._mock_point(xid)
        last_error = None
        for attempt in range(CONFIG.SCADA_RETRY + 1):
            try:
                point = await asyncio.wait_for(self._real_point(xid), timeout=CONFIG.SCADA_TIMEOUT_S)
                self._real_ok = True
                self.logs.append({"xid": xid, "attempt": attempt, "status": "OK", "data_status": "REAL"})
                return point
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                self._real_ok = False
                self.logs.append({"xid": xid, "attempt": attempt, "status": "FAIL", "error": last_error})
                await asyncio.sleep(0.05 * (2 ** attempt))
        if self.mode == "real":
            return ScadaPoint(xid=xid, value=None, quality="NOT_CONNECTED", data_status="UNAVAILABLE",
                              source="Scada-LTS", timestamp=datetime.now().isoformat(timespec="seconds"),
                              error=last_error)
        return self._mock_point(xid)

    async def query_points(self, xids: List[str], concurrency: int = 8) -> Dict:
        t0 = time.perf_counter()
        sem = asyncio.Semaphore(concurrency)

        async def one(x: str):
            async with sem:
                return await self.get_point(x)

        points = await asyncio.gather(*(one(x) for x in xids))
        elapsed = (time.perf_counter() - t0) * 1000
        statuses = {p.data_status for p in points}
        overall = "REAL" if statuses == {"REAL"} else ("UNAVAILABLE" if statuses == {"UNAVAILABLE"} else "MOCK")
        return {"points": [p.to_dict() for p in points], "concurrency": concurrency,
                "point_count": len(points), "elapsed_ms": round(elapsed, 2),
                "data_status": overall, "scada_mode": self.mode,
                "degraded": overall != "REAL"}

    async def active_alarms(self) -> Dict:
        # 真实环境：POST /api/events/search/；离线环境返回标注 MOCK 的告警
        if self.mode != "mock" and self._real_ok:
            try:
                client = await self._client_get()
                r = await client.post("/api/events/search/", json={"status": "ACTIVE"})
                r.raise_for_status()
                return {"alarms": r.json(), "data_status": "REAL", "source": "Scada-LTS"}
            except Exception as exc:
                self.logs.append({"alarm": "query", "status": "FAIL", "error": str(exc)})
        return {"alarms": [{
            "code": "ERR04", "severity": "CRITICAL", "device_id": "EQ-PORT-CRANE-03",
            "message": "主起升变频器加速运行过电流，设备跳停", "active": True,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "data_status": "MOCK", "source": "Scada-LTS(mock)"
        }], "data_status": "MOCK", "source": "Scada-LTS(mock)", "degraded": True}

    def query_points_sync(self, xids: List[str]) -> Dict:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.query_points(xids))
        raise RuntimeError("事件循环中请直接 await query_points()")


def contract_test() -> Dict:
    """SCADA 契约测试：16 个测点字段完整性 + 告警结构 + 数据状态标注。"""
    client = ScadaClient(mode="mock")
    points = client.points_meta["points"]
    xids = [p["xid"] for p in points]
    result = asyncio.run(client.query_points(xids))
    checks = []
    for p in result["points"]:
        ok = all(k in p for k in ("xid", "value", "quality", "timestamp", "data_status"))
        checks.append({"xid": p["xid"], "passed": ok, "data_status": p["data_status"]})
    alarms = asyncio.run(client.active_alarms())
    alarm_ok = bool(alarms["alarms"]) and all("code" in a and "data_status" in a for a in alarms["alarms"])
    passed = sum(c["passed"] for c in checks) + int(alarm_ok)
    total = len(checks) + 1
    return {"total": total, "passed": passed, "rate": round(passed / total, 4),
            "passed_target": passed == total, "points": checks,
            "alarm_contract": alarm_ok, "sample": result["points"][:3]}
