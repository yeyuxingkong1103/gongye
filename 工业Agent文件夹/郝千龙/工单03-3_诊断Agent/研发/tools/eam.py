# -*- coding: utf-8 -*-
"""EAM 工单系统工具（工单 03-4 任务 3）。

能力：
* 工单创建与幂等（workorder_id 唯一键，重试不重复建单）；
* 维修人员技能/资质/排班/负荷查询；
* 派工（必须携带主管审批人，未审批不得派发）；
* 状态同步与变更日志。

Mock 数据明确标记 ``data_status=MOCK``；真实环境替换 base_url 与鉴权即可。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

import httpx

# 维修人员画像（Mock）：技能标签与资质是硬性过滤条件
MOCK_TECHNICIANS = [
    {"tech_id": "T-001", "name": "张工", "site": "East_China",
     "skills": ["高压电工持证", "变频器维修", "IGBT更换"], "experience_years": 12,
     "current_load": 2, "max_load": 5, "on_shift": True},
    {"tech_id": "T-002", "name": "李工", "site": "East_China",
     "skills": ["低压电工", "接触器维修"], "experience_years": 5,
     "current_load": 1, "max_load": 5, "on_shift": True},
    {"tech_id": "T-003", "name": "王工", "site": "South_China",
     "skills": ["高压电工持证", "变频器维修"], "experience_years": 9,
     "current_load": 4, "max_load": 5, "on_shift": True},
    {"tech_id": "T-004", "name": "赵工", "site": "East_China",
     "skills": ["高压电工持证", "变频器维修", "PLC调试"], "experience_years": 8,
     "current_load": 0, "max_load": 5, "on_shift": False},
]


class EamClient:
    """EAM 客户端（Mock / 真实接口双模式）。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.mode = cfg.get("mode", "mock")
        self.base_url = cfg.get("base_url", "http://127.0.0.1:18888").rstrip("/")
        self.timeout = float(cfg.get("timeout_seconds", 3))
        self._orders: Dict[str, Dict[str, Any]] = {}
        self.call_log: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    async def query_technicians(self, site_id: str, required_skill: str) -> List[Dict[str, Any]]:
        """查询基地内在岗技师，返回技能、负荷与排班信息。"""
        if self.mode == "mock":
            await asyncio.sleep(0.02)
            return [t for t in MOCK_TECHNICIANS if t["site"] == site_id]
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.base_url}/api/eam/v1/technicians",
                                    params={"site": site_id, "skill": required_skill})
            resp.raise_for_status()
            return resp.json().get("items", [])

    # ------------------------------------------------------------------
    async def create_and_dispatch(self, payload: Dict[str, Any],
                                  approved_by: Optional[str] = None) -> Dict[str, Any]:
        """创建工单并按审批状态决定是否派工（幂等）。"""
        workorder_id = payload["workorder_id"]
        if workorder_id in self._orders:                 # 幂等：直接返回已有工单
            return {**self._orders[workorder_id], "idempotent": True}
        status = "已派工" if approved_by and payload.get("assignee") else "待审批"
        record = {
            "workorder_id": workorder_id,
            "status": status,
            "assignee": payload.get("assignee"),
            "approved_by": approved_by,
            "payload": payload,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "data_status": "MOCK" if self.mode == "mock" else "REAL",
            "idempotent": False,
        }
        if self.mode == "real":
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        f"{self.base_url}/api/eam/v1/workorder/create_and_dispatch",
                        json=payload, headers={"X-Approved-By": approved_by or ""})
                    resp.raise_for_status()
                    record.update(resp.json())
            except Exception as exc:                     # noqa: BLE001
                record.update({"status": "CREATE_FAILED", "error": str(exc)})
        self._orders[workorder_id] = record
        self._log("create_and_dispatch", status)
        return record

    async def update_status(self, workorder_id: str, status: str, operator: str,
                            reason: str = "") -> Dict[str, Any]:
        """同步工单状态（供维修反馈、审核、关闭使用）。"""
        order = self._orders.get(workorder_id)
        if not order:
            return {"workorder_id": workorder_id, "status": "NOT_FOUND", "ok": False}
        old = order["status"]
        order["status"] = status
        order.setdefault("history", []).append({
            "from": old, "to": status, "operator": operator,
            "reason": reason, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
        self._log("update_status", f"{old}->{status}")
        return {"workorder_id": workorder_id, "status": status, "ok": True}

    def get_order(self, workorder_id: str) -> Optional[Dict[str, Any]]:
        return self._orders.get(workorder_id)

    def _log(self, action: str, result: str) -> None:
        self.call_log.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                              "action": action, "result": result})

    def log_stats(self) -> Dict[str, Any]:
        return {"calls": len(self.call_log), "mode": self.mode,
                "orders": len(self._orders)}
