# -*- coding: utf-8 -*-
"""多 Agent 交接数据结构与三个专业 Agent（工单 03-3 任务 1 / P0-3）。

本模块只负责"上下文 + 专家能力"：
* ``HandoffEnvelope``：跨 Agent 传递的结构化上下文，禁止裸转交；
* ``HandoffRecord``：一次交接的审计记录（摘要、完整性、缺失字段）；
* ``DiagnosisSpecialist`` / ``SpareSpecialist`` / ``DispatchSpecialist``：
  分别复用 11 节点诊断图、03-4 ERP 工具、03-4 EAM 派工引擎。

调度与仲裁在 ``src.agent.multi_agent.SupervisorAgent``，拆分是为了满足
"每个 .py ≤300 行"的硬约束，同时保持单一职责。
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List

from src.tools.eam import EamClient
from src.tools.erp import ErpClient
from src.workorder.dispatcher import DispatchEngine


@dataclass
class HandoffEnvelope:
    """跨 Agent 传递的结构化上下文（诊断 JSON + 证据链 + 当前 State）。"""

    trace_id: str
    session_id: str
    query: str
    device_id: str
    site_id: str
    user_role: str
    diagnosis: Dict[str, Any] = field(default_factory=dict)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    state: Dict[str, Any] = field(default_factory=dict)
    extras: Dict[str, Any] = field(default_factory=dict)

    def payload(self) -> Dict[str, Any]:
        """返回参与摘要计算的完整上下文。"""
        return {
            "trace_id": self.trace_id, "session_id": self.session_id,
            "query": self.query, "device_id": self.device_id, "site_id": self.site_id,
            "user_role": self.user_role, "diagnosis": self.diagnosis,
            "evidence": self.evidence, "state": self.state, "extras": self.extras,
        }

    def digest(self) -> str:
        """上下文指纹：用于审计交接内容是否发生变化或丢失。"""
        raw = json.dumps(self.payload(), ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]

    def context_keys(self) -> List[str]:
        """非空上下文字段名，用于"上下文完整性"校验。"""
        return [k for k, v in self.payload().items() if v not in (None, "", [], {})]


@dataclass
class HandoffRecord:
    """一次 Agent 交接的审计记录。"""

    seq: int
    source: str
    target: str
    reason: str
    context_digest: str
    context_keys: List[str]
    context_complete: bool
    missing: List[str]
    summary: Dict[str, Any]
    at: str

    def as_dict(self) -> Dict[str, Any]:
        return {"seq": self.seq, "from": self.source, "to": self.target,
                "reason": self.reason, "context_digest": self.context_digest,
                "context_keys": self.context_keys,
                "context_complete": self.context_complete, "missing": self.missing,
                "context_summary": self.summary, "at": self.at}


class SpecialistAgent:
    """专业 Agent 基类：单一职责，输入/输出均为结构化上下文。"""

    name = "specialist"

    async def handle(self, env: HandoffEnvelope) -> Dict[str, Any]:  # pragma: no cover
        raise NotImplementedError


class DiagnosisSpecialist(SpecialistAgent):
    """诊断专家：复用单体 LangGraph（检索→SCADA→图谱→推理→安全→置信度）。"""

    name = "diagnosis_agent"

    def __init__(self, agent) -> None:
        self.agent = agent

    async def handle(self, env: HandoffEnvelope) -> Dict[str, Any]:
        result = await self.agent.run(
            query=env.query, session_id=env.session_id, device_id=env.device_id,
            site_id=env.site_id, user_role=env.user_role)
        output = result.get("output", {})
        return {
            "agent": self.name, "diagnosis": output,
            "evidence": output.get("evidence_sources", []),
            "steps": result.get("steps", 0),
            "tool_calls": result.get("tool_calls", 0),
            "trace_id": result.get("trace_id", env.trace_id),
        }


class SpareSpecialist(SpecialistAgent):
    """备件专家：ERP 并发查询 + 缺货判定 + 跨仓调拨草稿（不扣库存）。"""

    name = "spare_agent"

    def __init__(self, erp: ErpClient) -> None:
        self.erp = erp

    @staticmethod
    def _transfer_drafts(inventory: Dict[str, Any], site_id: str) -> List[Dict[str, Any]]:
        """本地缺件时生成调拨草稿：只给建议，库存变更必须走审批。"""
        drafts = []
        for item in inventory.get("items", []):
            if item.get("is_shortage") and item.get("cross_warehouse"):
                best = item["cross_warehouse"][0]
                drafts.append({
                    "type": "TRANSFER_DRAFT", "part_no": item["part_no"],
                    "from_site": best["site"], "to_site": site_id,
                    "quantity": item.get("quantity", 1), "eta_days": best["eta_days"],
                    "status": "待主管审批（不自动扣减库存）",
                })
        return drafts

    async def handle(self, env: HandoffEnvelope) -> Dict[str, Any]:
        spares = env.diagnosis.get("required_spares", []) or []
        parts = [{"part_no": s.get("part_no"), "quantity": s.get("quantity", 1)}
                 for s in spares if s.get("part_no")]
        inventory = await self.erp.query_many(parts, env.site_id)
        by_no = {row["part_no"]: row for row in inventory.get("items", [])}
        enriched = []
        for spare in spares:
            stock = by_no.get(spare.get("part_no"), {})
            enriched.append({**spare,
                             "local_stock": stock.get("local_stock"),
                             "is_shortage": stock.get("is_shortage"),
                             "stock_status": stock.get("stock_status", "UNKNOWN"),
                             "data_status": stock.get("stock_data_status", "UNAVAILABLE")})
        return {"agent": self.name, "inventory": inventory, "spares": enriched,
                "transfer_drafts": self._transfer_drafts(inventory, env.site_id),
                "blocked": not inventory.get("allow_auto_dispatch", False)}


class DispatchSpecialist(SpecialistAgent):
    """派工专家：EAM 在岗技师查询 + 资质硬过滤 + 加权排序，只出草案。"""

    name = "dispatch_agent"

    def __init__(self, eam: EamClient) -> None:
        self.eam = eam
        self.engine = DispatchEngine()

    async def handle(self, env: HandoffEnvelope) -> Dict[str, Any]:
        skill = env.diagnosis.get("estimated_hours_and_level", {}).get(
            "assignee_skill_required", "低压电工")
        workorder_stub = {"site_id": env.site_id, "required_skill": skill}
        technicians = await self.eam.query_technicians(env.site_id, skill)
        ranking = self.engine.rank(technicians, workorder_stub)
        return {"agent": self.name, "required_skill": skill, "dispatch": ranking,
                "draft_only": True, "approval_required": True}
