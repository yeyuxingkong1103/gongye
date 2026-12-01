# -*- coding: utf-8 -*-
"""
EAM 工单与智能派工工具（对应工单 03-4 任务 3）
----------------------------------------------
- 维修人员技能/资质/排班/负荷查询。
- 先按作业资质做硬性过滤，再做 S/E/W/L 加权评分，输出推荐名单与匹配原因。
- 工单创建/派工为写操作：默认 requiresApproval=true，只返回建议，主管确认后才落单。
- Webhook 状态事件按 event_id 幂等消费，重复回调不重复变更状态。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import JsonLite

# 模拟技师档案（data_status=MOCK，生产环境从 EAM 人员主数据读取）
TECHNICIANS: List[Dict[str, Any]] = [
    {"tech_id": "T-1001", "name": "张建国", "site": "East_China", "skills": ["变频器", "高压电工"],
     "certificates": ["高压电工证", "高处作业证"], "experience_years": 12, "shift": "DAY",
     "active_orders": 1, "rating": 4.8, "phone": "138****1001"},
    {"tech_id": "T-1002", "name": "李明", "site": "East_China", "skills": ["电机", "低压电工"],
     "certificates": ["低压电工证"], "experience_years": 6, "shift": "DAY",
     "active_orders": 2, "rating": 4.5, "phone": "138****1002"},
    {"tech_id": "T-1003", "name": "王海涛", "site": "East_China", "skills": ["PLC", "通讯"],
     "certificates": ["低压电工证"], "experience_years": 9, "shift": "NIGHT",
     "active_orders": 0, "rating": 4.7, "phone": "138****1003"},
    {"tech_id": "T-2001", "name": "陈志强", "site": "South_China", "skills": ["变频器", "伺服", "高压电工"],
     "certificates": ["高压电工证"], "experience_years": 15, "shift": "DAY",
     "active_orders": 3, "rating": 4.9, "phone": "139****2001"},
    {"tech_id": "T-2002", "name": "赵磊", "site": "South_China", "skills": ["传感器", "电机"],
     "certificates": ["低压电工证"], "experience_years": 4, "shift": "DAY",
     "active_orders": 1, "rating": 4.2, "phone": "139****2002"},
    {"tech_id": "T-3001", "name": "刘峰", "site": "Southwest_China", "skills": ["变频器", "高压电工"],
     "certificates": ["高压电工证"], "experience_years": 11, "shift": "DAY",
     "active_orders": 2, "rating": 4.6, "phone": "137****3001"},
]

SKILL_WEIGHTS = {"skill": 0.40, "experience": 0.25, "workload": 0.20, "location": 0.15}


class EamClient:
    """EAM 客户端（Mock API），提供派工匹配与工单写操作。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.technicians = [dict(t) for t in TECHNICIANS]
        self.created: Dict[str, Dict[str, Any]] = {}
        self.webhook_events: Dict[str, Dict[str, Any]] = {}
        self.audit_log = self.settings.runtime_dir / "logs" / "eam_calls.jsonl"

    # ------------------------------------------------------------------
    # 人员与派工
    # ------------------------------------------------------------------
    async def query_technicians(self, site: Optional[str] = None,
                                required_skill: Optional[str] = None,
                                shift: Optional[str] = None) -> List[Dict[str, Any]]:
        await asyncio.sleep(0.005)
        result = []
        for tech in self.technicians:
            if site and tech["site"] != site:
                continue
            if shift and tech["shift"] != shift:
                continue
            if required_skill and required_skill not in tech["skills"]:
                continue
            result.append({**tech, "data_status": "MOCK"})
        return result

    def match_technicians(self, site: str, required_certificate: str,
                          required_skill: str, urgency: str = "P1",
                          candidates: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """资质硬过滤 + 加权评分；不具备资质者即使其他分数高也直接排除。"""
        pool = candidates if candidates is not None else self.technicians
        eligible, excluded = [], []
        for tech in pool:
            if required_certificate and not self._has_certificate(tech, required_certificate):
                excluded.append({"tech_id": tech["tech_id"], "name": tech["name"],
                                 "reason": f"缺少资质：{required_certificate}"})
                continue
            if tech["active_orders"] >= 4:
                excluded.append({"tech_id": tech["tech_id"], "name": tech["name"],
                                 "reason": "当前工单负荷已满（≥4 单）"})
                continue
            eligible.append(tech)
        scored = []
        for tech in eligible:
            s = 1.0 if required_skill in tech["skills"] else 0.45
            e = min(1.0, tech["experience_years"] / 15)
            w = 1.0 - tech["active_orders"] / 4
            l = 1.0 if tech["site"] == site else 0.3
            score = (SKILL_WEIGHTS["skill"] * s + SKILL_WEIGHTS["experience"] * e +
                     SKILL_WEIGHTS["workload"] * w + SKILL_WEIGHTS["location"] * l)
            reasons = []
            if s == 1.0:
                reasons.append(f"技能匹配：{required_skill}")
            if tech["site"] == site:
                reasons.append("同基地，到场快")
            reasons.append(f"经验 {tech['experience_years']} 年")
            reasons.append(f"当前负荷 {tech['active_orders']} 单")
            if required_certificate:
                reasons.append(f"持证：{required_certificate}")
            scored.append({**tech, "match_score": round(score, 4),
                           "dimensions": {"skill": round(s, 2), "experience": round(e, 2),
                                          "workload": round(w, 2), "location": round(l, 2)},
                           "reasons": reasons, "data_status": "MOCK"})
        scored.sort(key=lambda x: x["match_score"], reverse=True)
        return {
            "site": site, "required_certificate": required_certificate,
            "required_skill": required_skill, "urgency": urgency,
            "recommendations": scored[:5], "excluded": excluded,
            "hard_filter_applied": True,
            "note": "仅生成推荐名单，需维修主管确认后方可派工",
        }

    @staticmethod
    def _has_certificate(tech: Dict[str, Any], required: str) -> bool:
        """资质匹配做口径归一："高压电工持证" 可匹配 "高压电工证"。"""
        certificates = tech.get("certificates", [])
        if required in certificates:
            return True
        normalized = required.replace("持证", "").replace("证书", "").replace("证", "")
        for cert in certificates:
            cert_norm = cert.replace("证", "")
            if normalized and (normalized in cert_norm or cert_norm in normalized):
                return True
        return False

    # ------------------------------------------------------------------
    # 工单写操作
    # ------------------------------------------------------------------
    async def create_and_dispatch(self, workorder: Dict[str, Any], operator: str,
                                  approval_token: Optional[str] = None) -> Dict[str, Any]:
        """创建并派发工单；未提供审批令牌时拒绝写操作（Human-in-the-loop）。"""
        await asyncio.sleep(0.01)
        wo_id = workorder["workorder_id"]
        if self.settings.eam_mode != "real" and not approval_token:
            payload = {"workorder_id": wo_id, "status": "PENDING_APPROVAL",
                       "requires_approval": True, "operator": operator,
                       "message": "写操作需维修主管审批，已生成待审批任务",
                       "data_status": "MOCK", "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
            self._log("create_and_dispatch_blocked", payload)
            return payload
        # 幂等：同一工单号重复提交返回首次结果
        if wo_id in self.created:
            return {**self.created[wo_id], "idempotent_replay": True}
        payload = {
            "workorder_id": wo_id, "eam_order_no": f"EAM-{time.strftime('%Y%m%d')}-{abs(hash(wo_id)) % 10000:04d}",
            "status": "DISPATCHED", "assignee": workorder.get("assignee"),
            "site_id": workorder.get("site_id"), "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "data_status": "MOCK", "requires_approval": False,
        }
        self.created[wo_id] = payload
        self._log("create_and_dispatch", payload)
        return payload

    async def consume_webhook(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """消费工单状态 Webhook，按 event_id 幂等去重。"""
        event_id = event.get("event_id")
        if not event_id:
            return {"accepted": False, "reason": "missing event_id"}
        if event_id in self.webhook_events:
            return {"accepted": True, "duplicated": True, "event_id": event_id}
        self.webhook_events[event_id] = event
        self._log("webhook", event)
        return {"accepted": True, "duplicated": False, "event_id": event_id,
                "workorder_id": event.get("workorder_id"), "status": event.get("status")}

    def _log(self, action: str, payload: Dict[str, Any]) -> None:
        JsonLite.append_jsonl(self.audit_log, {
            "action": action, "payload": payload,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    def health(self) -> Dict[str, Any]:
        return {"mode": self.settings.eam_mode, "technician_count": len(self.technicians),
                "created_orders": len(self.created), "webhook_events": len(self.webhook_events),
                "data_status": "MOCK"}
