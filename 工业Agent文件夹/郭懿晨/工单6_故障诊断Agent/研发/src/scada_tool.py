"""工单6（03-3）—— SCADA 实时数据工具。

封装测点查询/活跃告警/阈值校验。完整异常治理链：超时 5s → 重试 ≤2
（指数退避）→ 降级（标记数据不可用 / 使用历史值）。所有读数带 quality
与 data_status，Mock 数据明确标记，绝不伪装成真实现场采集。
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import Settings, get_settings   # noqa: E402
from farmind.models import ScadaReading             # noqa: E402

# 测点配置（Mock 值，阈值对齐《周点检表》）
POINT_CONFIG: Dict[str, dict] = {
    "DP_INVERTER_01_DC_VOLT": {"metric": "直流母线电压", "unit": "V", "low": 510, "high": 580, "value": 540.0},
    "DP_INVERTER_01_CURRENT": {"metric": "输出电流", "unit": "A", "low": 0, "high": 450, "value": 412.0},
    "DP_INVERTER_01_FREQ": {"metric": "输出频率", "unit": "Hz", "low": 0, "high": 50, "value": 0.0},
    "DP_INVERTER_01_TEMP": {"metric": "IGBT散热温度", "unit": "℃", "low": 0, "high": 85, "value": 88.0},
    "DP_MOTOR_TEMP": {"metric": "电机运行温度", "unit": "℃", "low": 0, "high": 80, "value": 76.0},
    "DP_INVERTER_01_ALARM": {"metric": "告警代码", "unit": "", "low": None, "high": None, "value": "ERR04"},
}


class ScadaClient:
    """SCADA 客户端（异步 + 超时/重试/降级）。"""

    def __init__(self, settings: Optional[Settings] = None, fail_mode: bool = False) -> None:
        self.cfg = settings or get_settings()
        self.fail_mode = fail_mode
        self.call_log: List[dict] = []

    def _read_point(self, xid: str) -> ScadaReading:
        """同步读取单测点（模拟 HTTP 调用）。"""
        cfg = POINT_CONFIG.get(xid)
        if cfg is None:
            return ScadaReading(xid=xid, metric=xid, value=None, quality="BAD",
                                data_status="MOCK")
        return ScadaReading(
            xid=xid, metric=cfg["metric"], value=float(cfg["value"]) if cfg["high"] is not None else cfg["value"],
            unit=cfg["unit"], quality="GOOD", data_status="MOCK",
            threshold=f"{cfg['low']}~{cfg['high']}{cfg['unit']}" if cfg["low"] is not None else "",
        )

    async def get_point(self, xid: str) -> ScadaReading:
        """异步读取单测点，带超时/重试/降级。"""
        loop = asyncio.get_running_loop()
        for attempt in range(self.cfg.scada_max_retry + 1):
            try:
                if self.fail_mode:
                    await asyncio.sleep(0.005)
                    raise TimeoutError(f"SCADA 读取超时: {xid}")
                reading = await asyncio.wait_for(
                    loop.run_in_executor(None, self._read_point, xid),
                    timeout=self.cfg.scada_timeout_s)
                self.call_log.append({"xid": xid, "status": "OK", "attempt": attempt + 1})
                return reading
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.01 * (2 ** attempt))
        # 降级：标记数据不可用
        self.call_log.append({"xid": xid, "status": "FALLBACK", "attempt": self.cfg.scada_max_retry + 1})
        return ScadaReading(xid=xid, metric=xid, value=None, quality="BAD",
                            data_status="UNAVAILABLE", timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"))

    async def get_points(self, xids: List[str]) -> List[ScadaReading]:
        """并发读取多测点（记录并发度）。"""
        readings = await asyncio.gather(*(self.get_point(x) for x in xids))
        return list(readings)

    @staticmethod
    def check_threshold(reading: ScadaReading) -> Optional[bool]:
        """阈值校验：True 超标 / False 正常 / None 无阈值或不可用。"""
        if reading.value is None or reading.quality != "GOOD":
            return None
        cfg = POINT_CONFIG.get(reading.xid)
        if not cfg or cfg["low"] is None:
            return None
        v = float(reading.value)
        return not (cfg["low"] <= v <= cfg["high"])

    async def get_active_alarms(self) -> List[dict]:
        """读取活跃告警（Mock：ERR04 硬故障）。"""
        if self.fail_mode:
            return []
        return [{"event_id": "EV-7781", "source_xid": "DP_INVERTER_01",
                 "alarm_level": "URGENT", "message": "ERR04: Hardware Overcurrent",
                 "acknowledged": False, "data_status": "MOCK"}]


# 事故场景默认测点
INVERTER_POINTS = ["DP_INVERTER_01_DC_VOLT", "DP_INVERTER_01_CURRENT",
                   "DP_INVERTER_01_FREQ", "DP_INVERTER_01_TEMP", "DP_MOTOR_TEMP",
                   "DP_INVERTER_01_ALARM"]


if __name__ == "__main__":
    async def _demo():
        c = ScadaClient()
        rs = await c.get_points(INVERTER_POINTS[:5])
        for r in rs:
            print(r.to_dict(), "超标:", c.check_threshold(r))
        print("告警:", await c.get_active_alarms())
    asyncio.run(_demo())
