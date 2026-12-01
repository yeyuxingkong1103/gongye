"""EAM 派工工具（工单03-4 集成）：生成工单 → 派工 → 状态机推进。

mock 按区域返回确定性派工结果，支撑 ERR04 trace（华东张工接单）；
real 走 HTTP，失败降级 mock。
"""
from __future__ import annotations

import time
from typing import Any

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger
from industrial_diag.utils.retry import call_with_resilience

logger = get_logger(__name__)

# 区域 → 值班工程师（确定性 mock）
_MOCK_AREA_ENGINEERS = {
    "华东": {"engineer": "张工", "engineer_id": "E-EAST-001", "phone": "138****2001"},
    "华南": {"engineer": "李工", "engineer_id": "E-SOUTH-001", "phone": "138****2002"},
    "华北": {"engineer": "王工", "engineer_id": "E-NORTH-001", "phone": "138****2003"},
    "default": {"engineer": "值班工程师", "engineer_id": "E-DUTY-001", "phone": "138****0000"},
}


def _route_area(text: str) -> str:
    for area in ["华东", "华南", "华北"]:
        if area in (text or ""):
            return area
    return "default"


def dispatch_workorder(workorder: dict, area: str = "华东",
                       timeout: float = 3.0) -> dict[str, Any]:
    """派工：将工单推送到 EAM，返回派工结果。失败降级 mock。"""
    endpoint = settings.eam_base_url
    if endpoint:
        try:
            return call_with_resilience(_dispatch_real, endpoint, workorder, area,
                                        timeout=timeout, retries=2)
        except Exception as e:  # noqa: BLE001
            logger.warning("EAM real 调用失败，降级 mock: %s", e)
    return _dispatch_mock(workorder, area)


def _dispatch_real(endpoint: str, workorder: dict, area: str) -> dict:
    import requests
    r = requests.post(f"{endpoint}/api/eam/workorder/dispatch",
                      json={"workorder": workorder, "area": area}, timeout=3)
    r.raise_for_status()
    return r.json()


def _dispatch_mock(workorder: dict, area: str) -> dict:
    info = _MOCK_AREA_ENGINEERS.get(area, _MOCK_AREA_ENGINEERS["default"])
    wo_id = workorder.get("workorder_id") or f"WO-{int(time.time())}"
    return {
        "workorder_id": wo_id,
        "area": area,
        "engineer": info["engineer"],
        "engineer_id": info["engineer_id"],
        "engineer_phone": info["phone"],
        "status": "已派工",
        "dispatched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "eam_mock",
    }


def update_workorder_status(workorder_id: str, status: str,
                            timeout: float = 3.0) -> dict[str, Any]:
    """推进工单状态机：已派工→已接单→处理中→已验收→已归档。"""
    endpoint = settings.eam_base_url
    if endpoint:
        try:
            return call_with_resilience(_update_real, endpoint, workorder_id, status,
                                        timeout=timeout, retries=2)
        except Exception as e:  # noqa: BLE001
            logger.warning("EAM 状态更新失败，降级 mock: %s", e)
    return {"workorder_id": workorder_id, "status": status,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": "eam_mock"}


def _update_real(endpoint: str, workorder_id: str, status: str) -> dict:
    import requests
    r = requests.post(f"{endpoint}/api/eam/workorder/status",
                      json={"workorder_id": workorder_id, "status": status}, timeout=3)
    r.raise_for_status()
    return r.json()
