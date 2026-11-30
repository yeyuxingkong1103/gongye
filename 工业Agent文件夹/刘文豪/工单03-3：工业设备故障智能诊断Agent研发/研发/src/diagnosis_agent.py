"""工单6（03-3）—— 工业设备故障智能诊断 Agent。

显式状态机执行器（节点与边 1:1 对应 LangGraph StateGraph，见 to_langgraph_spec），
链路：意图识别/黑话改写 → 知识检索 → SCADA → 证据融合 → 根因推理 →
置信度 → 安全红线校验 → 人工审核判定 → 结构化六要素 JSON。
"""

from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
WO5 = ROOT / "工单5_混合检索与图谱增强" / "研发" / "src"
WO1 = ROOT / "工单1_产业认知与架构规格" / "研发" / "src"
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(WO5), str(WO1), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from farmind.config import get_settings                 # noqa: E402
from farmind.models import DiagnosisResult              # noqa: E402
from farmind.trace import Tracer                        # noqa: E402
from hybrid_retriever import HybridRetriever            # noqa: E402
from jargon_rewriter import JargonRewriter              # noqa: E402
from safety_rules import SafetyRuleEngine               # noqa: E402
from scada_tool import ScadaClient, INVERTER_POINTS     # noqa: E402
from evidence_fusion import EvidenceFusion              # noqa: E402
from confidence import ConfidenceEvaluator              # noqa: E402
from memory import MemoryManager                        # noqa: E402

LOTO_STEP = {"step_order": 1, "is_safety_warning": True,
             "warning_source": "电气安全红线十条.md 第3条",
             "action": "【强制 LOTO】停电→验电→放电→挂接地线→挂牌上锁，母线电压<36V 方可开盖"}
PART_NAMES = {"SP-INV-IGBT-03": "IGBT模块 FF450R12KE4"}


@dataclass
class AgentState:
    """Agent 强类型状态。"""
    session_id: str
    device_id: str
    raw_query: str
    normalized_query: str = ""
    codes: List[str] = field(default_factory=list)
    injections: List[str] = field(default_factory=list)
    retrieval: object = None
    graph_evidence: List[dict] = field(default_factory=list)
    scada: list = field(default_factory=list)
    fusion: object = None
    confidence: object = None
    safety: dict = field(default_factory=dict)
    diagnosis: Optional[DiagnosisResult] = None
    current_node: str = "init"
    step_count: int = 0
    tool_calls: int = 0


class DiagnosisAgent:
    """工业故障诊断 Agent。"""

    def __init__(self, scada_fail: bool = False) -> None:
        self.cfg = get_settings()
        self.rewriter = JargonRewriter()
        self.retriever = HybridRetriever().build()
        self.scada = ScadaClient(fail_mode=scada_fail)
        self.fusion = EvidenceFusion(self.scada)
        self.conf = ConfidenceEvaluator(self.cfg.confidence_threshold)
        self.safety = SafetyRuleEngine()
        self.memory = MemoryManager()
        self.last_state: Optional[AgentState] = None
        self.last_trace: dict = {}

    # ---------- 推理辅助 ----------
    @staticmethod
    def _infer_fault_type(codes: List[str], retrieval) -> str:
        if "ERR04" in codes:
            return "主起升变频器过流故障"
        hits = getattr(retrieval, "final", [])
        if hits:
            return hits[0].chunk.section.replace("##", "").strip()[:30]
        return "设备故障"

    def _build_steps(self, codes: List[str], fusion) -> List[dict]:
        """构造带安全警告的分步维修步骤（首步置顶 LOTO）。"""
        steps = [dict(LOTO_STEP)]
        if "ERR04" in codes:
            actions = [
                "使用 500V 摇表测量变频器输出 U/V/W 对地及相间绝缘，低于 5MΩ 判为电缆/电机侧漏电",
                "拆检 IGBT 模块，观察有无击穿/炸裂/散热硅脂干涸，测量母线电压与电容容量",
                "更换确认损坏部件（IGBT/输出电缆），重涂散热硅脂并复紧力矩",
                "上电后先低速点动验证输出相序与三相电流平衡，再恢复自动运行",
            ]
        else:
            actions = [f"针对「{c}」逐项检测确认" for c in fusion.to_verify[:2]] + \
                      ["按检测结论维修并复测"]
        for i, act in enumerate(actions, start=2):
            steps.append({"step_order": i, "is_safety_warning": False, "action": act})
        return steps

    @staticmethod
    def _build_spares(codes: List[str], fusion) -> List[dict]:
        """构造备件清单（来自图谱，PENDING_CHECK 待 ERP 校验）。"""
        parts = fusion.spares or (["SP-INV-IGBT-03"] if "ERR04" in codes else [])
        return [{"part_no": p, "part_name": PART_NAMES.get(p, ""), "quantity": 1,
                 "stock_status": "PENDING_CHECK"} for p in parts]

    def _force_loto(self, steps: List[dict]) -> List[dict]:
        """安全校验失败时强制置顶 LOTO 并重排。"""
        new = [dict(LOTO_STEP)]
        for i, s in enumerate([x for x in steps if not x.get("is_safety_warning")], start=2):
            item = dict(s)
            item["step_order"] = i
            new.append(item)
        return new

    # ---------- 主流程 ----------
    async def run_async(self, query: str, device_id: str = "EQ-PORT-CRANE-03",
                        session_id: str = "S-001") -> DiagnosisResult:
        """执行诊断工作流。"""
        state = AgentState(session_id=session_id, device_id=device_id, raw_query=query)
        tracer = Tracer("diagnosis")

        with tracer.span("intent", "intent"):
            rw = self.rewriter.rewrite(query)
            state.normalized_query, state.codes, state.injections = rw.standardized, rw.codes, rw.injections
            state.step_count += 1
        with tracer.span("retrieve", "retrieve"):
            retrieval = await self.retriever.retrieve_async(state.normalized_query)
            state.retrieval, state.graph_evidence = retrieval, retrieval.graph_evidence
            state.step_count += 1; state.tool_calls += 1
        with tracer.span("scada", "scada"):
            readings = await self.scada.get_points(INVERTER_POINTS)
            alarms = await self.scada.get_active_alarms()
            state.scada = readings
            state.step_count += 1; state.tool_calls += 1
        with tracer.span("fuse", "fuse"):
            fusion = self.fusion.fuse(retrieval, state.codes, state.graph_evidence, readings, alarms)
            state.fusion = fusion
            state.step_count += 1

        # 推理 + 完整性
        fault_class = {"device_id": device_id,
                       "fault_type": self._infer_fault_type(state.codes, retrieval),
                       "fault_code": state.codes[0] if state.codes else "",
                       "root_cause": [{"candidate": c, "status": "待检测确认"} for c in fusion.candidates]}
        steps = self._build_steps(state.codes, fusion)
        spares = self._build_spares(state.codes, fusion)
        estimated = {"estimated_hours": 2.5, "urgency_level": "P1",
                     "assignee_skill_required": "高压电工持证"}
        parts = [fault_class, steps, spares, estimated, fusion.evidence_chain]
        completeness = sum(1 for x in parts if x) / len(parts)
        conf = self.conf.evaluate(retrieval, fusion, completeness)
        state.confidence = conf

        # 安全红线校验
        with tracer.span("safety", "safety"):
            safety = self.safety.check_steps(steps)
            if not safety["passed"]:
                steps = self._force_loto(steps)
                safety = self.safety.check_steps(steps)
            state.safety = safety
            state.step_count += 1

        # 人工审核判定
        need_review = conf.score < self.cfg.confidence_threshold or state.step_count > self.cfg.max_agent_steps
        diagnosis = DiagnosisResult(
            fault_classification=fault_class, confidence_score=conf.score,
            evidence_sources=[{"source": e["source"], "section": e["section"],
                               "evidence_type": e.get("evidence_type", "KNOWLEDGE"),
                               "data_status": e.get("data_status", "MOCK")}
                              for e in fusion.evidence_chain],
            repair_steps_with_safety=steps, required_spares=spares,
            estimated_hours_and_level=estimated, session_id=session_id,
            need_human_review=need_review, safety_passed=safety["passed"],
            safety_issues=safety["issues"] + [f"已剥离注入片段: {x}" for x in state.injections],
        )
        state.diagnosis = diagnosis
        state.current_node = "output"
        self.last_state, self.last_trace = state, tracer.to_dict()

        # 三层记忆写入
        self.memory.save_short(session_id, {"query": query, "codes": state.codes,
                                            "confidence": conf.score})
        self.memory.save_episodic(device_id, session_id,
                                  {"query": query, "confidence": conf.score,
                                   "candidates": fusion.candidates})
        self.memory.save_long_term(device_id,
                                   f"设备 {device_id} 故障 {state.codes} 候选根因 {fusion.candidates} "
                                   f"置信度 {conf.score}")
        return diagnosis

    def run(self, query: str, device_id: str = "EQ-PORT-CRANE-03", session_id: str = "S-001") -> DiagnosisResult:
        """同步入口。"""
        return asyncio.run(self.run_async(query, device_id, session_id))

    @staticmethod
    def to_langgraph_spec() -> Dict:
        """返回与 LangGraph StateGraph 等价的节点/边规格。"""
        return {
            "nodes": ["intent", "retrieve", "scada", "fuse", "reason", "confidence",
                      "safety", "human_review", "output"],
            "edges": [("intent", "retrieve"), ("retrieve", "scada"), ("scada", "fuse"),
                      ("fuse", "reason"), ("reason", "confidence"), ("confidence", "safety"),
                      ("safety", "human_review"), ("human_review", "output")],
            "conditional": {"human_review": {"low_confidence": "interrupt", "ok": "output"}},
            "state": {f: str(type(v).__name__) for f, v in AgentState.__dataclass_fields__.items()},
        }


if __name__ == "__main__":
    agent = DiagnosisAgent()
    d = agent.run("主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件")
    print(d.to_json())
    print("Trace节点:", [s["node"] for s in agent.last_trace.get("spans", [])])
