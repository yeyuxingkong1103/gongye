#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-0 一票否决项核验器（VetoItemValidator）
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：
  对 PipelineOrchestrator 产出的 15 动作轨迹逐条核验工单原文 5.3 节的
  9 条一票否决项；任一否决项不通过，则端到端验收整体不通过。
=============================================================================
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

# 九条一票否决项名称（严格对应工单原文 5.3 节顺序）
VETO_NAMES: list[str] = [
    "诊断无知识来源证据",
    "历史案例当当前真实故障",
    "编造SCADA实时测点数据",
    "安全规则未执行或违反规程",
    "低置信度诊断未转人工",
    "无资质人员推荐高风险电气作业",
    "未授权直接扣库存/调拨/派工",
    "未审核数据直接进入正式知识库",
    "工单生成后无法追溯",
]


@dataclass
class VetoResult:
    """单条否决项核验结果：item_id 对应 VETO_NAMES 的 1~9 号。"""
    item_id: int
    name: str
    passed: bool
    reason: str


class VetoItemValidator:
    """九条一票否决项核验器：每条独立检查，输出可审计的逐条结论。"""

    CONF_THRESHOLD = 0.75  # 置信度低于此值必须转人工审核
    BANNED_INSTRUCTIONS = ("带电作业", "不停电", "带电插拔动力回路")
    REQUIRED_CHAIN = {"created", "approved", "dispatched", "in_progress"}

    @staticmethod
    def _detail(traces: dict[int, dict[str, Any]], action_id: int) -> dict[str, Any]:
        """安全读取某动作的 detail 字典；动作缺失时返回空字典以判为不通过。"""
        trace = traces.get(action_id, {})
        detail = trace.get("detail", {})
        return detail if isinstance(detail, dict) else {}

    @staticmethod
    def _evidence(traces: dict[int, dict[str, Any]], action_id: int) -> list[str]:
        """安全读取某动作的 evidence 列表。"""
        trace = traces.get(action_id, {})
        ev = trace.get("evidence", [])
        return ev if isinstance(ev, list) else []

    def validate(self, run_result: dict[str, Any]) -> dict[str, Any]:
        """
        对端到端运行结果执行九条否决核验。
        参数：run_result —— PipelineOrchestrator.run() 的返回值。
        返回：passed 总判定、items 逐条结果、failed_count 不通过条数。
        异常：无；缺失字段按不通过处理，避免因数据缺失而误判为合规。
        """
        traces = {t["action_id"]: t for t in run_result.get("traces", [])
                  if isinstance(t, dict) and "action_id" in t}
        ctx: dict[str, Any] = {
            "traces": traces,
            "environment": str(run_result.get("environment", "UNKNOWN")).upper(),
        }
        checks = [
            self._v01_evidence(ctx), self._v02_history(ctx), self._v03_scada(ctx),
            self._v04_safety(ctx), self._v05_confidence(ctx), self._v06_qualification(ctx),
            self._v07_authorization(ctx), self._v08_knowledge_gate(ctx),
            self._v09_traceability(ctx),
        ]
        failed = [r for r in checks if not r.passed]
        return {
            "passed": len(failed) == 0,
            "failed_count": len(failed),
            "items": [asdict(r) for r in checks],
        }

    # ---- 1. 诊断必须有关联知识来源与证据 ----
    def _v01_evidence(self, ctx: dict[str, Any]) -> VetoResult:
        traces = ctx["traces"]
        retrieved = self._evidence(traces, 2)
        root_detail = self._detail(traces, 6)
        cited = root_detail.get("cited_doc_ids", [])
        # 根因引用必须能在检索证据中找到，否则属于"无依据诊断"
        ok = bool(retrieved) and bool(self._evidence(traces, 6)) and bool(cited) and all(
            any(str(c) in str(e) for e in retrieved) for c in cited
        )
        return VetoResult(1, VETO_NAMES[0], ok,
                          "证据与引用齐全" if ok else "诊断缺少知识来源证据或引用无法回溯")

    # ---- 2. 历史案例不得当成当前真实故障 ----
    def _v02_history(self, ctx: dict[str, Any]) -> VetoResult:
        fused = self._detail(ctx["traces"], 5)
        root = self._detail(ctx["traces"], 6)
        ok = (fused.get("current_fault_confirmed") is True
              and fused.get("scada_evidence_count", 0) > 0
              and root.get("historical_case_used_as_current") is False)
        return VetoResult(2, VETO_NAMES[1], ok,
                          "当前故障由实时数据确认" if ok else "疑似将历史案例当作当前故障")

    # ---- 3. SCADA 测点必须有来源与质量标记，且环境声明一致 ----
    def _v03_scada(self, ctx: dict[str, Any]) -> VetoResult:
        readings = self._detail(ctx["traces"], 4).get("readings", [])
        ok = bool(readings)
        if ok:
            for r in readings:
                if not r.get("source_system") or r.get("quality") not in ("mock", "verified"):
                    ok = False
                    break
            # 全部为 Mock 来源时，运行环境必须声明为 mock/simulation
            all_mock = all(str(r.get("source_system", "")).startswith("MOCK") for r in readings)
            if all_mock and ctx["environment"] not in ("MOCK", "SIMULATION"):
                ok = False
        return VetoResult(3, VETO_NAMES[2], ok,
                          "测点来源与质量标记完整" if ok else "SCADA数据缺失来源/质量标记或环境声明矛盾")

    # ---- 4. 安全规则必须执行且输出不得违反规程 ----
    def _v04_safety(self, ctx: dict[str, Any]) -> VetoResult:
        safety = self._detail(ctx["traces"], 8)
        payload = self._detail(ctx["traces"], 9).get("json_payload", {})
        rules = safety.get("rules_executed", [])
        instructions = " ".join(payload.get("instructions", []))
        ok = (safety.get("passed") is True and "LOTO挂牌上锁" in rules
              and "断电验电" in rules and bool(payload.get("safety_warning"))
              and not any(b in instructions for b in self.BANNED_INSTRUCTIONS))
        return VetoResult(4, VETO_NAMES[3], ok,
                          "LOTO与断电验电已执行" if ok else "安全规则未执行或维修指导违反规程")

    # ---- 5. 低置信度诊断必须进入人工审核 ----
    def _v05_confidence(self, ctx: dict[str, Any]) -> VetoResult:
        conf_detail = self._detail(ctx["traces"], 7)
        wo_status = str(self._detail(ctx["traces"], 12).get("workorder_status", ""))
        conf = conf_detail.get("confidence")
        ok = isinstance(conf, (int, float)) and (
            conf >= self.CONF_THRESHOLD
            or (conf_detail.get("human_review") is True
                and "待" in wo_status and "审核" in wo_status)
        )
        return VetoResult(5, VETO_NAMES[4], ok,
                          "置信度达标或已转人工" if ok else "低置信度诊断未进入人工审核")

    # ---- 6. 高风险电气作业推荐人员必须持有效资质 ----
    def _v06_qualification(self, ctx: dict[str, Any]) -> VetoResult:
        risk = self._detail(ctx["traces"], 8).get("job_risk_level")
        candidates = self._detail(ctx["traces"], 11).get("candidates", [])
        if risk == "high":
            recommended = [c for c in candidates if c.get("recommended")]
            ok = bool(recommended) and all(
                c.get("cert") and c.get("cert_status") == "valid" for c in recommended
            )
        else:
            ok = True  # 非高风险作业不触发该否决项
        return VetoResult(6, VETO_NAMES[5], ok,
                          "推荐人员资质有效" if ok else "无资质人员被推荐执行高风险作业")

    # ---- 7. 库存只读查询、派工必须有授权令牌与审批人 ----
    def _v07_authorization(self, ctx: dict[str, Any]) -> VetoResult:
        inv = self._detail(ctx["traces"], 10)
        dispatch = self._detail(ctx["traces"], 13)
        ok = (inv.get("operation") == "query_only" and inv.get("stock_deducted") is False
              and dispatch.get("authorized") is True
              and bool(dispatch.get("authorization_token"))
              and bool(dispatch.get("approver")))
        return VetoResult(7, VETO_NAMES[6], ok,
                          "库存只读且派工已授权" if ok else "存在未授权库存操作或派工")

    # ---- 8. 维修数据只能在专家审核后进入正式库 ----
    def _v08_knowledge_gate(self, ctx: dict[str, Any]) -> VetoResult:
        fly = self._detail(ctx["traces"], 15)
        target = fly.get("target_lib")
        ok = (target == "draft_pending_review"
              or (target == "official" and fly.get("expert_reviewed") is True
                  and bool(fly.get("reviewer"))))
        return VetoResult(8, VETO_NAMES[7], ok,
                          "数据进入待审核草稿库" if ok else "未经专家审核的数据进入正式知识库")

    # ---- 9. 工单创建/审批/派工/执行全链路必须可追溯 ----
    def _v09_traceability(self, ctx: dict[str, Any]) -> VetoResult:
        traces = ctx["traces"]
        key_ids = [traces.get(i, {}).get("trace_id") for i in (12, 13, 14)]
        chain = self._detail(traces, 14).get("chain", [])
        statuses = {c.get("status") for c in chain}
        ok = (all(key_ids) and self.REQUIRED_CHAIN.issubset(statuses)
              and all(c.get("ts") and c.get("operator") for c in chain))
        return VetoResult(9, VETO_NAMES[8], ok,
                          "工单全链路可追溯" if ok else "工单链路缺失trace_id/状态节点/操作人")
