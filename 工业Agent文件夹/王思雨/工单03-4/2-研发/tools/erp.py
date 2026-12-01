"""ERP 备件库存查询工具（工单03-4 集成）。

mock 按备件号返回确定性库存，支撑 ERR04 trace（FF450R12KE4 华东库存 12）；
real 走 HTTP，失败降级 mock。
"""
from __future__ import annotations

from typing import Any

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger
from industrial_diag.utils.retry import call_with_resilience

logger = get_logger(__name__)

# 确定性 mock 库存（与 data/raw/备件管理 清单一致）
_MOCK_STOCK = {
    "FF450R12KE4": {"part_no": "FF450R12KE4", "name": "变频器 IGBT 功率模块",
                    "warehouse": "华东库区", "stock": 12, "available": 12, "safety_stock": 6,
                    "unit": "件", "lead_time_days": 3},
    "KM1": {"part_no": "KM1", "name": "主接触器主触头", "warehouse": "华东库区",
            "stock": 8, "available": 8, "safety_stock": 4, "unit": "只", "lead_time_days": 2},
    "QF2": {"part_no": "QF2", "name": "断路器", "warehouse": "华东库区",
            "stock": 5, "available": 5, "safety_stock": 3, "unit": "只", "lead_time_days": 2},
    "DR-120-24": {"part_no": "DR-120-24", "name": "开关电源", "warehouse": "中心库区",
                  "stock": 20, "available": 20, "safety_stock": 10, "unit": "只", "lead_time_days": 1},
}


def query_spare_stock(part_no: str, warehouse: str | None = None,
                      timeout: float = 3.0) -> dict[str, Any]:
    """查询备件库存。优先 real HTTP，失败降级 mock。"""
    endpoint = settings.erp_base_url
    if endpoint:
        try:
            return call_with_resilience(_query_real, endpoint, part_no, warehouse,
                                        timeout=timeout, retries=2)
        except Exception as e:  # noqa: BLE001
            logger.warning("ERP real 调用失败，降级 mock: %s", e)
    return _query_mock(part_no, warehouse)


def _query_real(endpoint: str, part_no: str, warehouse: str | None) -> dict:
    import requests
    params = {"part_no": part_no}
    if warehouse:
        params["warehouse"] = warehouse
    r = requests.get(f"{endpoint}/api/erp/spare/stock", params=params, timeout=3)
    r.raise_for_status()
    return r.json()


def _query_mock(part_no: str, warehouse: str | None) -> dict:
    pn = (part_no or "").strip().upper()
    rec = _MOCK_STOCK.get(pn)
    if not rec:
        # 模糊匹配备件号片段
        for k, v in _MOCK_STOCK.items():
            if pn and (pn in k or k in pn):
                rec = v
                break
    if rec:
        out = dict(rec)
        if warehouse and warehouse not in out["warehouse"]:
            out["note"] = f"指定库区 {warehouse} 无该备件，{out['warehouse']} 可调拨"
        out["available_for_use"] = out["available"] >= 1
        out["source"] = "erp_mock"
        return out
    return {"part_no": pn, "stock": 0, "available": 0, "available_for_use": False,
            "note": "ERP 未查到该备件，请人工确认", "source": "erp_mock"}
