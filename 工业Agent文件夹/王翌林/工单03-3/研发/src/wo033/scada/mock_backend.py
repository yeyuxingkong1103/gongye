# -*- coding: utf-8 -*-
"""SCADA-LTS MOCK 后端（教学/离线场景）。

严格约束：所有响应均带 ``dataStatus: "MOCK"``、``source: "MOCK_SCADA_LTS"``；
如需真实现场数据，设置 ``WO033_SCADA_URL`` 并使用真实后端，MOCK 不会被静默启用。
"""
from __future__ import annotations

import asyncio
import random
import time
from typing import Dict, List

from ..common.config import CONFIG, load_agent_config, load_yaml


class MockScadaBackend:
    """按 YAML 场景生成 Scada-LTS 形态的原始响应。"""

    backend = "MOCK"

    def __init__(self, scenario: str = "err04_overheat", timeout_s: float = 0.05) -> None:
        self.cfg = load_yaml(CONFIG.CONFIG_DIR / "scada" / "scada_mock.yaml")
        self.scenario = scenario if scenario in self.cfg.get("scenarios", {}) else "err04_overheat"
        self.scenario_cfg = self.cfg["scenarios"][self.scenario]
        self.timeout_s = timeout_s
        self._session = ""
        self._fail_counter: Dict[str, int] = {}
        self.call_log: List[Dict] = []

    async def login(self) -> Dict:
        await asyncio.sleep(0.01)
        self._session = f"MOCK-SESSION-{int(time.time())}"
        return {"status": "OK", "sessionCookie": self._session,
                "ttl": self.cfg.get("login", {}).get("cookie_ttl_s", 1800),
                "dataStatus": "MOCK", "source": "MOCK_SCADA_LTS", "timestamp": int(time.time() * 1000)}

    async def fetch_point(self, xid: str) -> Dict:
        point = self.scenario_cfg.get("points", {}).get(xid, {})
        fail_times = int(self.scenario_cfg.get("timeout_attempts", 0) or 0)
        used = self._fail_counter.get(xid, 0)
        # 按场景配置的 timeout_attempts 决定前 N 次超时，而非整个场景永久失败，
        # 以便覆盖"重试后成功"与"重试耗尽降级"两条异常治理链路。
        if fail_times and used < fail_times:
            self._fail_counter[xid] = used + 1
            await asyncio.sleep(min(self.timeout_s, 0.02))
            raise asyncio.TimeoutError(f"MOCK timeout for {xid} (attempt {used + 1})")
        await asyncio.sleep(0.005 + random.random() * 0.003)
        age_s = float(self.scenario_cfg.get("age_s", 1))
        return {
            "status": "OK", "xid": xid, "value": point.get("value"),
            "unit": point.get("unit", ""), "quality": point.get("quality", "GOOD"),
            "timestamp": int((time.time() - age_s) * 1000),
            "dataStatus": "MOCK", "source": "MOCK_SCADA_LTS",
            "name": self._point_name(xid),
        }

    async def fetch_active_alarms(self) -> Dict:
        await asyncio.sleep(0.01)
        alarms = []
        for alarm in self.scenario_cfg.get("alarms", []) or []:
            alarms.append({**alarm, "activeTime": int((time.time() - 30) * 1000),
                           "dataStatus": "MOCK", "source": "MOCK_SCADA_LTS"})
        return {"status": "OK", "data": alarms, "count": len(alarms),
                "dataStatus": "MOCK", "source": "MOCK_SCADA_LTS",
                "timestamp": int(time.time() * 1000)}

    def _point_name(self, xid: str) -> str:
        for point in load_yaml(CONFIG.CONFIG_DIR / "agent" / "single.yaml").get("scada", {}).get("points", []):
            if point.get("xid") == xid:
                return point.get("name", xid)
        return xid

    def historical_snapshot(self, xid: str) -> Dict:
        """降级用历史快照：与当前场景同值，但明确标记 HISTORICAL。"""
        point = self.scenario_cfg.get("points", {}).get(xid, {})
        return {
            "status": "OK", "xid": xid, "value": point.get("value"),
            "unit": point.get("unit", ""), "quality": "HISTORICAL",
            "timestamp": int((time.time() - 3600) * 1000), "dataStatus": "HISTORICAL",
            "source": "MOCK_SCADA_HISTORY", "name": self._point_name(xid),
        }
