# -*- coding: utf-8 -*-
"""EAM 技师资源池与工单 Mock 后端（对齐工单01 EAM 契约）。"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import json_read, now_iso, today_compact


class EamMockBackend:
    """提供人员查询与 EAM 工单落库（内存 + 调用方持久化）。"""

    def __init__(self, data_path: Optional[Path] = None) -> None:
        data = json_read(data_path or CONFIG.TECHNICIAN_MOCK, default={}) or {}
        self.meta = data.get("meta", {})
        self.technicians: List[Dict] = data.get("technicians", [])
        self.workorders: Dict[str, Dict] = {}

    def query_technicians(self, site: str = "", require_cert: str = "",
                          on_duty_only: bool = False) -> List[Dict]:
        rows = []
        for tech in self.technicians:
            if site and tech.get("site") != site:
                continue
            if require_cert and require_cert not in (tech.get("certificates") or []):
                continue
            if on_duty_only and not tech.get("on_duty"):
                continue
            rows.append(copy.deepcopy(tech))
        return rows

    def all_technicians(self) -> List[Dict]:
        return copy.deepcopy(self.technicians)

    def get_technician(self, technician_id: str) -> Optional[Dict]:
        for tech in self.technicians:
            if tech.get("technician_id") == technician_id:
                return copy.deepcopy(tech)
        return None

    def create_workorder(self, payload: Dict) -> Dict:
        seq = len(self.workorders) + 1
        eam_no = f"EAM-WO-{today_compact()}-{seq:04d}"
        record = {
            "eam_workorder_no": eam_no, "payload": copy.deepcopy(payload),
            "status": "ASSIGNED", "created_at": now_iso(), "data_status": "MOCK",
        }
        self.workorders[eam_no] = record
        return record

    def sync_status(self, eam_workorder_no: str, status: str) -> Dict:
        record = self.workorders.get(eam_workorder_no)
        if not record:
            return {"eam_workorder_no": eam_workorder_no, "synced": False,
                    "error": "EAM 工单不存在"}
        record["status"] = status
        record["updated_at"] = now_iso()
        return {"eam_workorder_no": eam_workorder_no, "synced": True,
                "status": status, "data_status": "MOCK"}

    def list_workorders(self) -> List[Dict]:
        return list(self.workorders.values())

    def stats(self) -> Dict:
        return {"backend": "MOCK", "technicians": len(self.technicians),
                "eam_workorders": len(self.workorders)}
