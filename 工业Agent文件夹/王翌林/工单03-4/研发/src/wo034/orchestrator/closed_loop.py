# -*- coding: utf-8 -*-
"""业务闭环编排：诊断 -> 建单 -> ERP -> 派工审批 -> EAM -> 反馈 -> 审核 -> 知识沉淀。"""
from __future__ import annotations

from typing import Dict, List, Optional

from ..common.rbac import Actor
from ..workorder.constants import STATUS_CLOSED
from .runtime import Runtime


class ClosedLoop:
    """把 03-4 六项任务串成可演示、可断言的一条主链路。"""

    def __init__(self, runtime: Runtime) -> None:
        self.rt = runtime

    def run(self, *args, **kwargs) -> Dict:
        """同步入口（脚本/测试）；事件循环内请使用 ``await run_async``。"""
        import asyncio

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.run_async(*args, **kwargs))
        raise RuntimeError("已在事件循环中，请使用 await ClosedLoop.run_async(...)")

    async def run_async(self, diagnosis: Dict, site_id: str = "华东",
                        technician_id: str = "T-1003", feedback: Optional[Dict] = None,
                        commit_sha: str = "", supervisor: Optional[Actor] = None,
                        expert: Optional[Actor] = None) -> Dict:
        rt = self.rt
        actors = rt.actors()
        supervisor = supervisor or actors["supervisor"]
        expert = expert or actors["expert"]
        technician = Actor(technician_id, "维修技师", "technician",
                           site_id, ["高压电工证", "高处作业证"])
        steps: List[Dict] = []

        created = rt.workorders.create_from_diagnosis(diagnosis, supervisor, site_id=site_id)
        workorder_id = created["workorder"]["workorder_id"]
        steps.append({"step": "create_workorder", "status": "OK",
                      "workorder_id": workorder_id,
                      "idempotent_replay": created.get("idempotent_replay", False)})

        spare = await self._check_spares(workorder_id, supervisor)
        rt.workorders.fill_spare_result(workorder_id, spare["results"],
                                        spare["transfer_drafts"], supervisor)
        steps.append({"step": "erp_inventory", "status": "BLOCKED" if spare["dispatch_blocked"]
                      else "OK", "summary": {
                          "unknown": spare["unknown_parts"], "shortage": spare["shortage_parts"],
                          "drafts": [d["draft_id"] for d in spare["transfer_drafts"]],
                          "p95_ms": rt.erp_client.metrics.snapshot()["p95_ms"]}})
        if spare["dispatch_blocked"]:
            recommend = rt.dispatch.recommend(workorder_id, supervisor)
            steps.append({"step": "dispatch_blocked", "status": "BLOCKED",
                          "reasons": recommend.get("block_reasons", [])})
            return {"workorder_id": workorder_id, "blocked": True, "steps": steps,
                    "transfer_drafts": spare["transfer_drafts"],
                    "final_status": (rt.store.mysql.get(workorder_id) or {}).get("status"),
                    "recommendations": recommend.get("recommendations", [])}

        recommend = rt.dispatch.recommend(workorder_id, supervisor)
        steps.append({"step": "dispatch_recommend", "status": "OK",
                      "recommended": recommend["dispatch"]["recommended_technician_id"],
                      "approval_id": recommend["approval"]["approval_id"],
                      "excluded": recommend.get("excluded", [])})
        approval_id = recommend["approval"]["approval_id"]

        dispatched = rt.dispatch.approve_and_dispatch(
            workorder_id, approval_id, supervisor, technician_id, "主管确认派工")
        steps.append({"step": "eam_dispatch", "status": "OK",
                      "eam_workorder_no": dispatched["eam"]["eam_workorder_no"],
                      "technician_id": technician_id,
                      "token": dispatched["token"]["token"][:12] + "..."})

        started = rt.workorders.start_repair(workorder_id, technician)
        steps.append({"step": "start_repair", "status": started["to_status"]})

        payload = rt.store.mysql.get(workorder_id)["payload"]
        fb = feedback or self.build_feedback(payload)
        submitted = rt.feedback.submit(workorder_id, fb, technician)
        steps.append({"step": "feedback", "status": submitted["status"],
                      "mismatch": submitted["mismatch"]})

        reviewed = rt.feedback.review(workorder_id, "PASS", expert, "维修记录完整，同意入库")
        steps.append({"step": "expert_review", "status": reviewed["status"],
                      "knowledge_eligible": reviewed["knowledge_eligible"]})

        knowledge = rt.knowledge.ingest(workorder_id, expert, commit_sha=commit_sha)
        steps.append({"step": "knowledge_ingest", "status": knowledge["status"],
                      "version": knowledge.get("version"),
                      "case_id": (knowledge.get("case") or {}).get("case_id"),
                      "regression": (knowledge.get("regression") or {}).get("hit_at_3")})

        final = rt.store.mysql.get(workorder_id)
        return {
            "workorder_id": workorder_id,
            "blocked": False,
            "final_status": final["status"] if final else None,
            "closed": bool(final and final["status"] == STATUS_CLOSED),
            "steps": steps,
            "knowledge": knowledge,
            "events": len(rt.store.mysql.list_events(workorder_id, limit=500)),
            "status_history": rt.store.mysql.status_history(workorder_id),
        }

    async def _check_spares(self, workorder_id: str, actor: Actor) -> Dict:
        wo = self.rt.store.mysql.get(workorder_id)
        return await self.rt.erp_tool.query_for_workorder(wo, actor.user_id)

    @staticmethod
    def build_feedback(payload: Dict) -> Dict:
        """根据工单生成一份符合现场实际的维修反馈（演示数据）。"""
        fc = payload.get("fault_classification") or {}
        steps = [s.get("action") for s in payload.get("repair_steps_with_safety") or []]
        spares = [{"part_no": s["part_no"], "part_name": s.get("part_name", ""),
                   "quantity": int(s.get("quantity", 1) or 1)}
                  for s in payload.get("required_spares") or []]
        root = (fc.get("root_cause") or [{}])[0]
        root_text = root.get("candidate") if isinstance(root, dict) else str(root)
        return {
            "workorder_id": payload.get("workorder_id"),
            "actual_fault": {"fault_type": fc.get("fault_type", "设备异常"),
                             "confirmed_root_cause": root_text or "现场确认设备部件老化"},
            "repair_record": {
                "actual_steps": [s for s in steps if s][:4] or ["停机断电并执行 LOTO", "更换故障部件"],
                "actual_spares": spares,
                "actual_hours": round(float(
                    (payload.get("estimated_hours_and_level") or {})
                    .get("estimated_hours", 3.0)) + 0.3, 1),
            },
            "photos": ["data/uploads/port_crane_err04_01.jpg"],
            "report_files": ["data/uploads/igbt_test_report.pdf"],
            "trial_run_result": "空载 5 分钟、带载 15 分钟运行正常，母线电压 540V，输出电流 28A",
            "technician_feedback": "已按安全规程完成更换，设备试运行正常",
            "expert_review": {"status": "PENDING", "reviewer": None},
        }
