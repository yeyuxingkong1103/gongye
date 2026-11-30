#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务3 —— EAM 工单创建、智能派工与主管审批门禁。
评分 Score = 0.35S + 0.25E + 0.20W + 0.20L；资质硬过滤先于评分；
写操作未经主管确认不得执行（一票否决），越权尝试记录告警。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import time
from typing import Any

from config import (ROLE_PERMISSIONS, SCORE_WEIGHTS, SITE_MATCH_SCORE,
                    SITE_MISMATCH_SCORE)
from state_machine import StateMachine

WRITE_ROLES = {"supervisor", "admin"}


class EAMDispatchService:
    """EAM 集成服务：资质硬过滤 + 加权评分 + 审批门禁 + 越权告警。"""

    def __init__(self, state_machine: StateMachine | None = None,
                 mongodb: Any = None) -> None:
        """注入状态机与 MongoDB（用于记录越权告警）。"""
        self.state_machine = state_machine
        self.mongodb = mongodb
        self.last_filter_report: dict[str, Any] = {}

    @staticmethod
    def compute_score(candidate: dict[str, Any], required_skills: list[str],
                      site_id: str) -> float:
        """
        计算派工评分：Score = 0.35S + 0.25E + 0.20W + 0.20L。
        S 技能资质匹配度；E 故障维修经验；W 工作负荷适配度；L 基地及地理位置适配度。
        """
        skills = set(candidate.get("skills", []))
        need = set(required_skills)
        s = len(skills & need) / len(need) if need else 1.0
        e = min(1.0, max(0.0, float(candidate.get("experience", 0.0))))
        w = min(1.0, max(0.0, 1.0 - float(candidate.get("load", 1.0))))
        l = SITE_MATCH_SCORE if candidate.get("site") == site_id else SITE_MISMATCH_SCORE
        return round(SCORE_WEIGHTS["S"] * s + SCORE_WEIGHTS["E"] * e
                     + SCORE_WEIGHTS["W"] * w + SCORE_WEIGHTS["L"] * l, 6)

    @staticmethod
    def filter_by_qualification(candidates: list[dict[str, Any]],
                                required_skills: list[str],
                                required_certificates: list[str]
                                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """
        资质硬过滤（必须先于评分）：证书必须全部满足，技能至少匹配一项。
        不合格者直接剔除，不能因经验/负荷得分高而被选中。
        """
        qualified, rejected = [], []
        for person in candidates:
            certs = set(person.get("certificates", []))
            skills = set(person.get("skills", []))
            missing_certs = [c for c in required_certificates if c not in certs]
            skill_hit = bool(skills & set(required_skills)) if required_skills else True
            if missing_certs or not skill_hit:
                reason = f"缺少资质{','.join(missing_certs)}" if missing_certs else "技能不匹配"
                rejected.append({"name": person.get("name"), "reason": reason + "，硬过滤"})
            else:
                qualified.append(person)
        return qualified, rejected

    def recommend(self, candidates: list[dict[str, Any]], workorder: dict[str, Any],
                  stock_result: dict[str, Any] | None = None) -> dict[str, Any]:
        """生成推荐名单与原因；库存未知时直接阻断派工。"""
        if stock_result and stock_result.get("stock_data_status") == "UNKNOWN":
            return {"ok": False, "code": "ERR_STOCK_UNKNOWN_BLOCK", "blocked": True,
                    "recommendations": [], "filtered_out": [],
                    "message": "ERP 库存未知，阻断自动派工，不得假定库存充足"}
        site_id = workorder.get("site_id", "")
        skills = workorder.get("assignee_skills_required", [])
        certs = workorder.get("required_certificates", ["高压电工"])
        qualified, rejected = self.filter_by_qualification(candidates, skills, certs)
        ranked = [{"name": p.get("name"), "site": p.get("site"),
                   "score": self.compute_score(p, skills, site_id),
                   "reason": f"资质达标；技能匹配、经验{p.get('experience')}、负荷{p.get('load')}",
                   "qualified": True}
                  for p in qualified]
        ranked.sort(key=lambda x: x["score"], reverse=True)
        self.last_filter_report = {"qualified_count": len(qualified),
                                   "rejected_count": len(rejected)}
        return {"ok": True, "code": "OK", "blocked": False,
                "recommendations": ranked, "filtered_out": rejected}

    def create_and_dispatch(self, workorder_id: str, candidates: list[dict[str, Any]],
                            workorder: dict[str, Any], approved_by: str | None,
                            approval_conclusion: str, role: str,
                            stock_result: dict[str, Any] | None = None
                            ) -> dict[str, Any]:
        """
        EAM 创建并派工接口的核心逻辑（对应 POST /api/eam/v1/workorder/create_and_dispatch）。
        校验顺序：权限 → 审批 → 库存 → 资质 → 写操作。
        """
        # 权限隔离：低权限用户无法越权建单/派工，并记录告警
        if role not in WRITE_ROLES or "create_workorder" not in ROLE_PERMISSIONS.get(role, set()):
            self._alert(workorder_id, role, "ERR_FORBIDDEN")
            return {"ok": False, "code": "ERR_FORBIDDEN",
                    "message": "越权尝试创建/派工，已记录安全告警"}
        # Human-in-the-loop：未确认不得执行任何写操作（一票否决）
        if not approved_by or not approval_conclusion:
            self._alert(workorder_id, role, "ERR_APPROVAL_REQUIRED")
            return {"ok": False, "code": "ERR_APPROVAL_REQUIRED",
                    "message": "EAM 工单创建与正式派工须维修主管确认"}
        rec = self.recommend(candidates, workorder, stock_result)
        if not rec["ok"]:
            return rec
        if not rec["recommendations"]:
            return {"ok": False, "code": "ERR_NO_QUALIFIED_CANDIDATE",
                    "filtered_out": rec["filtered_out"],
                    "message": "资质硬过滤后无合格人员，禁止派工"}
        eam_no = f"EAM{time.strftime('%Y%m%d')}-{int(time.time()*1000)%100000:05d}"
        if self.state_machine:
            current = self.state_machine.current_state(workorder_id)
            if current == "PENDING_CREATE":
                self.state_machine.transition(workorder_id, "PENDING_APPROVAL", approved_by,
                                              "SUBMIT_FOR_APPROVAL")
            self.state_machine.transition(
                workorder_id, "DISPATCHED", approved_by, "WORKORDER_DISPATCHED",
                {"eam_no": eam_no, "approval_conclusion": approval_conclusion,
                 "approved_by": approved_by})
        return {"ok": True, "code": "OK", "eam_workorder_no": eam_no,
                "recommendations": rec["recommendations"],
                "filtered_out": rec["filtered_out"], "state": "DISPATCHED",
                "event_emitted": "WORKORDER_DISPATCHED", "approved_by": approved_by,
                "trace_id": f"tr-{int(time.time()*1000)}"}

    def _alert(self, workorder_id: str, role: str, code: str) -> None:
        """记录越权/未审批告警，供工单05 Trace 与安全审计使用。"""
        if self.mongodb:
            self.mongodb.insert("security_alerts", {"workorder_id": workorder_id,
                                                    "role": role, "code": code,
                                                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")})
