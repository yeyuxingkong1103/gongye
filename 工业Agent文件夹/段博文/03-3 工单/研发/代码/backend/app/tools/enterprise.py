"""
工单03-3 与 03-4 业务系统的工具客户端（备件 / 派工）。

说明：03-3 的备件 Agent 与派工 Agent 需要调用 03-4 的 ERP / EAM 工具。
本客户端优先请求 03-4 的真实接口；不可达时使用内置 Mock 并标记 MOCK，
绝不在 03-3 内伪造“库存充足”或“已派工”的结论。
"""
from typing import Dict

import httpx

from app import config

# trust_env=False：避免企业代理环境影响内网服务调用；复用连接降低握手开销
_HTTP = httpx.Client(timeout=config.ENTERPRISE_TIMEOUT, trust_env=False)


class EnterpriseToolClient:
    """ERP / EAM 工具客户端。"""

    def query_spare(self, part_no: str, site_id: str) -> Dict:
        """查询备件库存；异常时返回 UNKNOWN 并阻断自动派工。"""
        try:
            response = _HTTP.post(
                f"{config.ENTERPRISE_BASE_URL}/api/v1/tools/erp/query_spare_inventory",
                json={"part_no": part_no, "site_id": site_id},
            )
            response.raise_for_status()
            data = response.json().get("data", {})
            data.setdefault("source", "03-4 ERP")
            return data
        except Exception as exc:
            return {"part_no": part_no, "site_id": site_id, "stock_status": "UNKNOWN",
                    "is_shortage": None, "error": str(exc), "data_status": "MOCK",
                    "source": "03-3 内置Mock（03-4 不可达）"}

    def match_technicians(self, site_id: str, skill: str, limit: int = 3) -> Dict:
        """查询可派工人员；异常时返回空名单，不臆造人员。"""
        try:
            response = _HTTP.post(
                f"{config.ENTERPRISE_BASE_URL}/api/v1/tools/eam/match_technicians",
                json={"site_id": site_id, "skill": skill, "limit": limit},
            )
            response.raise_for_status()
            return response.json().get("data", {})
        except Exception as exc:
            return {"candidates": [], "error": str(exc), "data_status": "MOCK",
                    "source": "03-3 内置Mock（03-4 不可达）"}


_client = None


def get_enterprise_tool() -> EnterpriseToolClient:
    global _client
    if _client is None:
        _client = EnterpriseToolClient()
    return _client
