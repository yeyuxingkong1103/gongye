# -*- coding: utf-8 -*-
"""多 Agent 总调度：SupervisorAgent（工单 03-3 任务 1 / P0-3）。

职责
----
1. **任务委派**：诊断 → 备件 → 派工，按需推进；
2. **结果整合**：把诊断六要素、备件库存、派工草案合并为同一响应；
3. **冲突仲裁**：备件缺货与立即派工冲突时，以"备件可用性"优先并留痕；
4. **硬门槛**：低置信度（<0.75）、安全未通过、证据为空时直接转人工；
5. **防失控**：最大交接次数默认 8，超限转人工。

与单体版关系：共用同一 ``DiagnosticAgent`` 与同一 Golden Set，
``eval/eval_architecture.py`` 负责两种架构的准确率 / 交接次数 / Token 对比。

工程约束：未审批前只生成派工草案与调拨草稿，不创建工单、不扣减库存。
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List

from src.agent.handoff import (DiagnosisSpecialist, DispatchSpecialist,
                               HandoffEnvelope, HandoffRecord, SpareSpecialist)
from src.core.config import get_settings
from src.core.tokens import estimate_obj_tokens
from src.tools.eam import EamClient
from src.tools.erp import ErpClient


class SupervisorAgent:
    """多 Agent 总调度：委派 → 整合 → 冲突仲裁 → 转人工。"""

    name = "supervisor"

    def __init__(self, diagnosis_agent, config_path: str | None = None,
                 max_handoffs: int | None = None) -> None:
        self.settings = get_settings(config_path)
        self.max_handoffs = int(max_handoffs if max_handoffs is not None
                                else self.settings.get("agent.max_handoffs", 8))
        self.threshold = float(self.settings.get("agent.confidence_threshold", 0.75))
        self.diagnosis = DiagnosisSpecialist(diagnosis_agent)
        self.spare = SpareSpecialist(ErpClient(self.settings.section("erp")))
        self.dispatch = DispatchSpecialist(EamClient(self.settings.section("eam")))

    # ------------------------------------------------------------------
    def _record(self, seq: int, source: str, target: str, reason: str,
                env: HandoffEnvelope, required: List[str],
                summary: Dict[str, Any]) -> HandoffRecord:
        """生成交接审计记录，并校验必需上下文是否齐全。"""
        keys = env.context_keys()
        missing = [k for k in required if k not in keys]
        return HandoffRecord(
            seq=seq, source=source, target=target, reason=reason,
            context_digest=env.digest(), context_keys=keys,
            context_complete=not missing, missing=missing, summary=summary,
            at=time.strftime("%Y-%m-%dT%H:%M:%S"))

    # ------------------------------------------------------------------
    async def run(self, query: str, session_id: str = "multi-default",
                  device_id: str = "EQ-PORT-CRANE-03", site_id: str = "East_China",
                  user_role: str = "technician") -> Dict[str, Any]:
        """执行多 Agent 诊断：诊断 → 备件 → 派工（按需），返回合并结果。"""
        t0 = time.perf_counter()
        trace_id = f"MT-{uuid.uuid4().hex[:12]}"
        env = HandoffEnvelope(trace_id=trace_id, session_id=session_id, query=query,
                              device_id=device_id, site_id=site_id, user_role=user_role)
        handoffs: List[HandoffRecord] = []
        token_used = estimate_obj_tokens(env.payload())

        # ---- Hop 1：Supervisor → 诊断专家 ----
        handoffs.append(self._record(
            1, "supervisor", self.diagnosis.name, "故障根因推理与六要素生成", env,
            ["trace_id", "query", "device_id", "site_id"],
            {"query": query, "device_id": device_id}))
        diag = await self.diagnosis.handle(env)
        env.diagnosis = diag["diagnosis"]
        env.evidence = diag["evidence"]
        env.state = {"steps": diag.get("steps"), "tool_calls": diag.get("tool_calls")}
        token_used += estimate_obj_tokens(diag["diagnosis"])

        output = dict(env.diagnosis or {})
        confidence = float(output.get("confidence_score", 0) or 0)
        safety_ok = bool(output.get("safety_check", {}).get("passed", False))
        review_reason = ""

        # 安全 / 置信度是硬门槛：不通过就不进入备件与派工
        if confidence < self.threshold:
            review_reason = f"置信度 {confidence:.2f} 低于阈值 {self.threshold}，转人工"
        elif not safety_ok:
            review_reason = "安全红线校验未通过，转人工"
        elif not env.evidence:
            review_reason = "证据链为空，转人工"
        if review_reason:
            return self._finish(output, handoffs, review_reason, token_used, t0, trace_id)

        # ---- Hop 2：诊断 → 备件专家 ----
        if len(handoffs) >= self.max_handoffs:
            return self._finish(output, handoffs, "超过最大交接次数，转人工",
                                token_used, t0, trace_id)
        handoffs.append(self._record(
            len(handoffs) + 1, self.diagnosis.name, self.spare.name,
            "核验备件可用性并生成调拨草稿", env,
            ["diagnosis", "evidence", "trace_id"],
            {"fault_code": output.get("fault_classification", {}).get("fault_code"),
             "confidence": confidence, "spares": len(output.get("required_spares", []))}))
        spare = await self.spare.handle(env)
        env.extras["inventory"] = spare["inventory"]
        token_used += estimate_obj_tokens(spare["inventory"])

        # ---- Hop 3：备件 → 派工专家 ----
        if len(handoffs) >= self.max_handoffs:
            return self._finish(output, handoffs, "超过最大交接次数，转人工",
                                token_used, t0, trace_id)
        handoffs.append(self._record(
            len(handoffs) + 1, self.spare.name, self.dispatch.name,
            "资质匹配与派工草案生成", env,
            ["diagnosis", "extras", "trace_id"],
            {"shortage": spare["inventory"].get("shortage_count"),
             "blocked": spare["blocked"]}))
        dispatch = await self.dispatch.handle(env)
        token_used += estimate_obj_tokens(dispatch["dispatch"])

        # ---- 冲突仲裁：备件缺货 vs 立即派工 ----
        arbitration = None
        recommended = dispatch["dispatch"].get("recommended")
        if spare["inventory"].get("shortage_count", 0) > 0 and recommended:
            arbitration = {
                "conflict": "备件缺货与立即派工冲突",
                "resolution": "以【备件可用性】优先：派工挂起，先走跨仓调拨",
                "basis": [f"本地缺件 {spare['inventory']['shortage_count']} 项",
                          f"推荐技师 {recommended.get('tech_id')} 资质满足但缺件",
                          "未审批前不得扣减库存、不得派工"],
                "decided_by": "supervisor",
            }

        # ---- 结果整合 ----
        output["required_spares"] = spare["spares"]
        output["dispatch_draft"] = {
            "draft_only": True, "approval_required": True,
            "recommended": recommended,
            "rejected": dispatch["dispatch"].get("rejected", []),
            "blocked_by_spare": bool(spare["blocked"] or arbitration),
            "transfer_drafts": spare["transfer_drafts"],
        }
        output["multi_agent"] = {
            "agents": ["supervisor", self.diagnosis.name, self.spare.name,
                       self.dispatch.name],
            "handoff_count": len(handoffs),
            "arbitration": arbitration,
            "context_integrity": all(h.context_complete for h in handoffs),
            "draft_only": True,
        }
        output["human_approval_required"] = bool(
            arbitration or output.get("safety_check", {}).get("high_risk"))
        return self._finish(output, handoffs, "", token_used, t0, trace_id,
                            arbitration=arbitration)

    # ------------------------------------------------------------------
    def _finish(self, output: Dict[str, Any], handoffs: List[HandoffRecord],
                review_reason: str, tokens: int, t0: float, trace_id: str,
                arbitration: Dict[str, Any] | None = None) -> Dict[str, Any]:
        """统一封装返回体，保证单体/多 Agent 两种模式字段对齐。"""
        need_review = bool(review_reason) or bool(output.get("need_human_review"))
        return {
            "mode": "multi_agent",
            "trace_id": trace_id,
            "output": output,
            "need_human_review": need_review,
            "review_reason": review_reason or output.get("review_reason", ""),
            "handoffs": [h.as_dict() for h in handoffs],
            "handoff_count": len(handoffs),
            "max_handoffs": self.max_handoffs,
            "arbitration": arbitration,
            "token_estimate": tokens,
            "context_integrity": all(h.context_complete for h in handoffs),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
