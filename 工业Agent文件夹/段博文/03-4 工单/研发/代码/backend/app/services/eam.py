"""
工单03-4 EAM 工单创建与状态同步服务。

契约：POST /api/eam/v1/workorder/create_and_dispatch
写操作前置条件（缺一不可）：
1. 维修主管已审批派工（approved_by 非空）；
2. 安全校验通过；
3. 已指定具备资质的维修人员。
未满足条件时直接拒绝，不允许“先建单后补审批”。
"""
import json
import time
from datetime import datetime
from typing import Dict

from app import config


class EAMError(Exception):
    """EAM 接口异常。"""


class EAMService:
    def __init__(self):
        self.log_file = config.LOG_DIR / "eam_calls.jsonl"
        self._seq = 0

    def _log(self, payload: Dict) -> None:
        with open(self.log_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def validate_before_create(self, order: Dict) -> None:
        """创建前硬校验：审批、安全、人员三项。"""
        dispatch = order.get("dispatch", {})
        if not dispatch.get("approved_by"):
            raise EAMError("未经维修主管审批，禁止创建/派发 EAM 工单")
        if not order.get("safety", {}).get("passed"):
            raise EAMError("安全校验未通过，禁止创建 EAM 工单")
        if not dispatch.get("assignee_id"):
            raise EAMError("未指定维修人员，禁止创建 EAM 工单")

    def create_and_dispatch(self, order: Dict, scenario: str = None) -> Dict:
        """创建 EAM 工单并派发；带重试与结构化错误。"""
        self.validate_before_create(order)
        scenario = scenario or config.EAM_SCENARIO
        last_error = None
        for attempt in range(3):
            try:
                if scenario == "fail":
                    raise EAMError("EAM 接口 503：模拟服务不可用")
                self._seq += 1
                eam_no = f"EAM{datetime.now().strftime('%Y%m%d')}{self._seq:04d}"
                payload = {
                    "contract": "POST /api/eam/v1/workorder/create_and_dispatch",
                    "workorder_id": order["workorder_id"], "device_id": order["device_id"],
                    "fault_code": order["fault_code"], "assignee_id": order["dispatch"]["assignee_id"],
                    "spares": [spare["part_no"] for spare in order.get("spares", [])],
                    "safety_passed": True,
                }
                time.sleep(0.02)  # 模拟网络耗时
                self._log({"ts": datetime.now().isoformat(), "action": "create_and_dispatch",
                           "attempt": attempt, "request": payload, "status": 200, "response": eam_no})
                return {"eam_workorder_no": eam_no, "status": "DISPATCHED", "data_status": "MOCK",
                        "contract": payload["contract"], "synced_at": datetime.now().isoformat()}
            except Exception as exc:
                last_error = exc
                time.sleep(0.05 * (2 ** attempt))
        self._log({"ts": datetime.now().isoformat(), "action": "create_and_dispatch",
                   "status": 503, "error": str(last_error)})
        raise EAMError(f"EAM 工单创建失败（已重试 3 次）：{last_error}")

    def sync_status(self, eam_workorder_no: str, status: str) -> Dict:
        """同步 EAM 工单状态。"""
        self._log({"ts": datetime.now().isoformat(), "action": "sync_status",
                   "eam_workorder_no": eam_workorder_no, "status": status})
        return {"eam_workorder_no": eam_workorder_no, "status": status,
                "synced_at": datetime.now().isoformat(), "data_status": "MOCK"}


_service = None


def get_eam() -> EAMService:
    global _service
    if _service is None:
        _service = EAMService()
    return _service
