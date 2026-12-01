# -*- coding: utf-8 -*-
"""EAM 客户端：人员查询、工单创建与状态同步（Mock 后端，可替换真实 HTTP）。"""
from __future__ import annotations

import copy
from typing import Dict, List, Optional

from ..common.errors import UpstreamError
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso
from .mock_backend import EamMockBackend


class EamClient:
    """EAM 写接口封装；默认 Mock，响应显式标注 data_status=MOCK。"""

    def __init__(self, backend: Optional[EamMockBackend] = None,
                 store: Optional[LayeredStore] = None) -> None:
        self.backend = backend or EamMockBackend()
        self.store = store

    def query_technicians(self, site: str = "", require_cert: str = "",
                          on_duty_only: bool = False) -> List[Dict]:
        return self.backend.query_technicians(site, require_cert, on_duty_only)

    def create_and_dispatch(self, workorder: Dict, technician: Dict,
                            approval: Dict, planned_start: str = "") -> Dict:
        payload = workorder.get("payload") or workorder
        if not technician:
            raise UpstreamError("EAM 派工缺少维修人员")
        body = {
            "workorder_no": payload.get("workorder_no"),
            "source": payload.get("source"),
            "site_id": payload.get("site_id"),
            "device_id": (payload.get("fault_classification") or {}).get("device_id"),
            "fault_code": (payload.get("fault_classification") or {}).get("fault_code"),
            "urgency_level": (payload.get("estimated_hours_and_level") or {}).get("urgency_level"),
            "estimated_hours": (payload.get("estimated_hours_and_level") or {}).get("estimated_hours"),
            "assignee": {"technician_id": technician.get("technician_id"),
                         "name": technician.get("name"),
                         "certificates": technician.get("certificates", [])},
            "approval": {"approval_id": approval.get("approval_id"),
                         "approver": approval.get("approver"),
                         "decided_at": approval.get("decided_at"),
                         "conclusion": approval.get("status")},
            "planned_start": planned_start or now_iso(),
        }
        record = self.backend.create_workorder(body)
        if self.store is not None:
            self.store.mongo.insert("eam_workorders", {
                **copy.deepcopy(record), "technician": copy.deepcopy(technician),
                "approval_id": approval.get("approval_id"),
                "created_at": record.get("created_at", now_iso())})
        return {"eam_workorder_no": record["eam_workorder_no"], "status": record["status"],
                "data_status": "MOCK", "request": body,
                "synced_at": now_iso()}

    def sync_status(self, eam_workorder_no: str, status: str,
                    workorder_id: str = "") -> Dict:
        result = self.backend.sync_status(eam_workorder_no, status)
        if self.store is not None:
            self.store.mongo.insert("eam_workorders", {
                "eam_workorder_no": eam_workorder_no, "workorder_id": workorder_id,
                "status": status, "sync": result, "created_at": now_iso()})
        return result

    def stats(self) -> Dict:
        return self.backend.stats()
