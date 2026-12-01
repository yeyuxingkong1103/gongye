"""SCADA 取数工具：实时/历史曲线（电压、电流、温度、报警）。

mock 模式按故障码/设备返回确定性读数，支撑 ERR04 等 trace 复现；
real 模式走 HTTP，超时失败降级 mock，不阻断诊断。
"""
from __future__ import annotations

from typing import Any

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger
from industrial_diag.utils.retry import call_with_resilience

logger = get_logger(__name__)

# 确定性 mock 读数（按故障码/设备关键字路由），保证 trace 可复现
_MOCK_READINGS = {
    "err04": {
        "device": "港口门机主起升汇川 MD500 变频器",
        "dc_bus_voltage_v": 540, "dc_bus_status": "正常",
        "igbt_temp_c": 95, "igbt_temp_status": "过高（阈值 85℃）",
        "output_current_peak_a": 185, "output_current_status": "加速瞬间电流尖峰",
        "output_freq_hz": 0, "motor_speed_rpm": 0,
        "alarm_code": "ERR04", "alarm_time": "2026-11-27 14:22:08",
        "history": {"近24h报警次数": 3, "同故障复发": True},
    },
    "err05": {
        "device": "港口门机主起升变频器", "dc_bus_voltage_v": 538, "dc_bus_status": "正常",
        "igbt_temp_c": 88, "igbt_temp_status": "偏高", "output_current_peak_a": 172,
        "output_current_status": "运行过流", "alarm_code": "ERR05",
        "alarm_time": "2026-11-27 13:05:42", "history": {"近24h报警次数": 1},
    },
    "default": {
        "device": "未知设备", "dc_bus_voltage_v": None, "igbt_temp_c": None,
        "output_current_peak_a": None, "alarm_code": None,
        "note": "SCADA 无该设备实时数据，请现场确认",
    },
}


def _route(text: str) -> str:
    t = (text or "").upper()
    if "ERR04" in t or ("加速" in text and "过流" in text):
        return "err04"
    if "ERR05" in t:
        return "err05"
    return "default"


def fetch_scada(device_or_query: str, timeout: float = 3.0) -> dict[str, Any]:
    """取 SCADA 读数。优先 real HTTP，失败降级 mock。返回 dict。"""
    endpoint = settings.scada_base_url
    if endpoint:
        try:
            return call_with_resilience(_fetch_real, endpoint, device_or_query,
                                        timeout=timeout, retries=2)
        except Exception as e:  # noqa: BLE001
            logger.warning("SCADA real 调用失败，降级 mock: %s", e)
    return _fetch_mock(device_or_query)


def _fetch_real(endpoint: str, device: str) -> dict:
    import requests
    r = requests.get(f"{endpoint}/api/scada/readings", params={"device": device}, timeout=3)
    r.raise_for_status()
    return r.json()


def _fetch_mock(device_or_query: str) -> dict:
    key = _route(device_or_query)
    reading = dict(_MOCK_READINGS[key])
    reading["source"] = "scada_mock"
    return reading
