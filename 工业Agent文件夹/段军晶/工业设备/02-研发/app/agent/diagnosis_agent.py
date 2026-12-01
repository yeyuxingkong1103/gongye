# -*- coding: utf-8 -*-
"""
工业设备故障智能诊断 Agent（对应工单 03-3）
--------------------------------------------
以显式状态机（兼容 LangGraph 思路）实现：
输入 → 黑话改写 → 混合检索 → 图谱增强 → SCADA 实时校验 → 多源证据融合
     → 根因推理 → 安全红线校验 → 置信度评估 → 人工审核 → 结构化 JSON 输出

关键约束：
- 置信度 <0.75 必须转人工；高风险作业必须主管审批。
- 历史案例只能作为候选根因（status=待检测确认），不得直接认定当前设备故障。
- SCADA 数据区分 REAL / MOCK / DEGRADED，禁止把模拟数据伪装成现场实测。
- 每步写 Trace 与 Checkpoint，支持中断恢复；步数≤20、工具调用≤15。
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.agent.safety import SafetyGuard
from app.core.config import get_settings
from app.core.llm_client import get_llm
from app.core.storage import JsonDocumentStore, JsonLite
from app.integrations.scada import ScadaClient
from app.knowledge.knowledge_base import KnowledgeBase
from app.monitor.trace import TraceContext, get_trace_store
from app.retrieval.hybrid import HybridRetrievalEngine

HIGH_VOLTAGE_HINTS = ("变频器", "母线", "IGBT", "高压", "10kV", "380V", "电容")


@dataclass
class AgentState:
    """强类型 Agent State：覆盖会话、证据、推理、安全与审核状态。"""

    session_id: str
    query: str
    device_id: str = "EQ-PORT-CRANE-03"
    site_id: str = "East_China"
    normalized_query: str = ""
    rewrite: Dict[str, Any] = field(default_factory=dict)
    retrieval: Dict[str, Any] = field(default_factory=dict)
    graph: Dict[str, Any] = field(default_factory=dict)
    scada: Dict[str, Any] = field(default_factory=dict)
    fusion: Dict[str, Any] = field(default_factory=dict)
    diagnosis: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    confidence_breakdown: Dict[str, Any] = field(default_factory=dict)
    safety: Dict[str, Any] = field(default_factory=dict)
    review_status: str = "NOT_REQUIRED"
    current_node: str = "input"
    steps: int = 0
    tool_calls: int = 0
    trace_id: str = ""
    memory_hits: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "RUNNING"
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()


class DiagnosisAgent:
    """单 Agent 诊断实现（另有 Supervisor 多 Agent 编排见文件底部）。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.kb = KnowledgeBase.get()
        self.kb.ensure_ready()
        self.engine = HybridRetrievalEngine(self.kb)
        self.scada = ScadaClient()
        self.safety = SafetyGuard()
        self.trace_store = get_trace_store()
        self.llm = get_llm()
        self.docs = JsonDocumentStore()
        self.checkpoint_dir = self.settings.runtime_dir / "agent_sessions"
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 主流程
    # ------------------------------------------------------------------
    async def run(self, query: str, device_id: str = "EQ-PORT-CRANE-03",
                  site_id: Optional[str] = None, session_id: Optional[str] = None,
                  resume: bool = False) -> Dict[str, Any]:
        session_id = session_id or f"SES-{uuid.uuid4().hex[:10]}"
        state = self._load_checkpoint(session_id) if resume else None
        if state is None:
            state = AgentState(session_id=session_id, query=query, device_id=device_id,
                               site_id=site_id or self.settings.site_default)
        trace = self.trace_store.new_trace(query, device_id=device_id)
        state.trace_id = trace.trace_id
        try:
            # 1. 输入与黑话识别（检索内部完成改写）
            self._step(state, "input")
            with trace.span("blacktalk_rewrite"):
                state.scada["active_alarms"] = await self.scada.get_active_alarms()
                state.tool_calls += 1
            # 2. 混合检索
            self._step(state, "retrieval")
            with trace.span("hybrid_retrieval", strategy="parent_child"):
                state.retrieval = await self.engine.retrieve(query, strategy="parent_child")
            state.normalized_query = state.retrieval.get("normalized_query", query)
            state.rewrite = state.retrieval.get("rewrite", {})
            # 3. 图谱
            self._step(state, "graph")
            with trace.span("graph_query"):
                state.graph = state.retrieval.get("graph", {})
            # 4. SCADA 实时校验
            self._step(state, "scada")
            with trace.span("scada_query"):
                state.scada.update(await self._query_scada())
            # 5. 证据融合
            self._step(state, "fusion")
            with trace.span("evidence_fusion"):
                state.fusion = self._fuse_evidence(state)
            # 6. 根因推理
            self._step(state, "reasoning")
            with trace.span("root_cause_reasoning"):
                diagnosis = self._build_diagnosis(state)
            # 7. 安全校验
            self._step(state, "safety_check")
            with trace.span("safety_gate"):
                safety_out = self.safety.ensure_compliant_steps(
                    diagnosis["repair_steps_with_safety"],
                    fault_text=diagnosis["fault_classification"]["fault_type"], confidence=0.8)
                diagnosis["repair_steps_with_safety"] = safety_out["steps"]
                state.safety = safety_out["check"]
                if safety_out["rebuilt"]:
                    trace.add_alert("SAFETY_REBUILT", "P1", "维修步骤缺失 LOTO，已强制重构")
            # 8. 置信度
            self._step(state, "confidence")
            with trace.span("confidence_scoring"):
                confidence, breakdown = self._score_confidence(state, diagnosis)
                state.confidence = confidence
                state.confidence_breakdown = breakdown
                diagnosis["confidence_score"] = confidence
            # 9. 人工审核判定
            self._step(state, "human_review")
            with trace.span("human_review_gate"):
                state.review_status = ("PENDING_REVIEW"
                                       if confidence < self.settings.min_confidence
                                       else "NOT_REQUIRED")
                if state.review_status == "PENDING_REVIEW":
                    trace.add_alert("LOW_CONFIDENCE", "P1",
                                    f"置信度 {confidence:.2f} < {self.settings.min_confidence}，转人工")
                    self._enqueue_review(state, diagnosis)
            # 10. 输出
            self._step(state, "output")
            diagnosis["session_id"] = session_id
            diagnosis["trace_id"] = trace.trace_id
            diagnosis["review_status"] = state.review_status
            diagnosis["confidence_breakdown"] = state.confidence_breakdown
            diagnosis["evidence_quality"] = state.fusion.get("evidence_level")
            diagnosis["data_status"] = state.scada.get("data_status", "MOCK")
            diagnosis["safety_check"] = state.safety
            diagnosis["meta"] = {
                "agent_mode": "single", "steps": state.steps,
                "tool_calls": state.tool_calls, "max_steps": self.settings.max_graph_steps,
                "retrieval_config": self.settings.retrieval_config_version,
                "commit_sha": self.settings.commit_sha,
                "max_step_reached": state.steps >= self.settings.max_graph_steps,
            }
            state.diagnosis = diagnosis
            state.status = "COMPLETED"
            self._save_checkpoint(state)
            self._write_memory(state)
            summary = self.trace_store.save(trace)
            diagnosis["trace_summary"] = {
                "trace_id": summary["trace_id"], "total_ms": summary["total_ms"],
                "span_count": summary["span_count"], "alerts": summary["alerts"],
            }
            self.docs.insert("diagnoses", diagnosis)
            return diagnosis
        except Exception as exc:  # noqa: BLE001 - 保留状态用于恢复与排障
            state.status = "FAILED"
            state.error = f"{type(exc).__name__}: {exc}"
            trace.add_alert("AGENT_FAILED", "P1", state.error)
            self._save_checkpoint(state)
            self.trace_store.save(trace)
            return {"status": "FAILED", "error": state.error, "session_id": session_id,
                    "trace_id": trace.trace_id}

    # ------------------------------------------------------------------
    # 工具与融合
    # ------------------------------------------------------------------
    async def _query_scada(self) -> Dict[str, Any]:
        points = await self.scada.query_points([
            "DP_INVERTER_01_DC_VOLT", "DP_INVERTER_01_TEMP", "DP_INVERTER_01_FREQ",
            "DP_INVERTER_01_CURRENT_A", "DP_INVERTER_01_CURRENT_B",
            "DP_INVERTER_01_CURRENT_C", "DP_MOTOR_01_TEMP",
        ])
        points["cross_check"] = self.scada.cross_check(points["points"])
        return points

    def _fuse_evidence(self, state: AgentState) -> Dict[str, Any]:
        """对齐知识、图谱、SCADA 与告警，输出确认事实/候选原因/待验证项。"""
        checks = state.scada.get("cross_check", {})
        anomalies = checks.get("anomalies", [])
        confirmed, candidates, pending = [], [], []
        for check in checks.get("checks", []):
            if not check["passed"]:
                confirmed.append(f"{check['metric']} 实测 {check['value']}{check['unit']}，"
                                 f"超出标准 {check['expected']}（{check['source']}）")
            else:
                confirmed.append(f"{check['metric']} 实测 {check['value']}{check['unit']} 在标准范围内")
        for result in state.graph.get("results", []):
            for cause in result.get("root_causes", [])[:2]:
                candidates.append({"source": "GRAPH", "candidate": cause})
        for item in state.retrieval.get("results", [])[:3]:
            heading = item.get("heading", "")
            if "案例" in heading:
                candidates.append({"source": "KNOWLEDGE", "candidate": heading})
        if state.scada.get("data_status") in ("MOCK", "DEGRADED", "UNAVAILABLE"):
            pending.append("SCADA 为模拟/降级数据，需现场仪表复核确认")
        if not anomalies:
            pending.append("未发现实时参数越限，需补充绝缘电阻与模块温度检测")
        else:
            pending.append("需摇测输出电缆绝缘并复测 IGBT 模块温度")
        level = "HIGH" if anomalies and state.graph.get("results") else (
            "MEDIUM" if state.retrieval.get("results") else "LOW")
        return {
            "confirmed_facts": confirmed, "candidate_causes": candidates,
            "pending_verification": pending, "anomalies": anomalies,
            "evidence_level": level,
            "scada_status": state.scada.get("data_status", "MOCK"),
            "alarm_codes": [a.get("code") for a in state.scada.get("active_alarms", {}).get("alarms", [])],
        }

    # ------------------------------------------------------------------
    # 推理与输出
    # ------------------------------------------------------------------
    def _build_diagnosis(self, state: AgentState) -> Dict[str, Any]:
        top_chunks = state.retrieval.get("results", [])
        case_chunk = next((c for c in top_chunks if "案例" in c.get("heading", "")), None)
        top_graph = (state.graph.get("results") or [{}])[0]
        rewrite = state.rewrite or {}
        codes = [e for e in rewrite.get("entities", []) if re.fullmatch(r"(ERR\d{2}|BF|SF/ERR)", str(e).upper())]
        fault_code = (top_graph.get("fault_code") or (codes[0] if codes else "待确认"))
        fault_name = top_graph.get("fault_name") or self._fault_name_from_chunk(case_chunk)
        root_causes = []
        for cause in (top_graph.get("root_causes") or [])[:2]:
            root_causes.append({"candidate": cause, "status": "待检测确认"})
        if not root_causes and case_chunk:
            root_causes.append({"candidate": self._extract_field(case_chunk["content"], "根本原因")
                                or "待现场检测确认", "status": "待检测确认"})
        diagnosis = {
            "fault_classification": {
                "device_id": state.device_id,
                "fault_type": fault_name,
                "fault_code": fault_code,
                "root_cause": root_causes or [{"candidate": "待补充检测", "status": "待检测确认"}],
            },
            "confidence_score": 0.0,
            "evidence_sources": self._evidence_sources(state),
            "repair_steps_with_safety": self._build_steps(state, case_chunk, top_graph),
            "required_spares": self._required_spares(state, top_graph, case_chunk),
            "estimated_hours_and_level": self._estimate(state, fault_name),
            "evidence_chain": {
                "confirmed_facts": state.fusion.get("confirmed_facts", []),
                "candidate_causes": state.fusion.get("candidate_causes", []),
                "pending_verification": state.fusion.get("pending_verification", []),
            },
            "notes": ["历史案例仅作为候选依据，不能据此认定本机已发生相同故障",
                      "SCADA 模拟数据已标注 MOCK，现场处置前须复核实测值"],
        }
        return diagnosis

    def _evidence_sources(self, state: AgentState) -> List[Dict[str, Any]]:
        sources = []
        for item in state.retrieval.get("results", [])[:3]:
            meta = item.get("metadata", {})
            sources.append({
                "source": item.get("doc_name"), "section": item.get("heading"),
                "match_rate": item.get("scores", {}).get("final"),
                "evidence_type": "HISTORICAL_CASE" if "案例" in item.get("heading", "") else "KNOWLEDGE",
                "chunk_id": item.get("chunk_id"), "safety": meta.get("has_safety", False),
            })
        for point in state.scada.get("points", []):
            if point.get("xid") in ("DP_INVERTER_01_TEMP", "DP_INVERTER_01_DC_VOLT"):
                sources.append({"source": "Scada-LTS", "metric": point["xid"],
                                "value": point.get("value"), "unit": point.get("unit"),
                                "quality": point.get("quality"),
                                "data_status": point.get("data_status"),
                                "evidence_type": "REALTIME"})
        for result in state.graph.get("results", [])[:1]:
            sources.append({"source": "Neo4j/LocalGraph", "section": result.get("fault_code"),
                            "match_rate": 1.0, "evidence_type": "KNOWLEDGE_GRAPH",
                            "paths": result.get("paths", [])[:3]})
        return sources

    def _build_steps(self, state: AgentState, case_chunk: Optional[Dict[str, Any]],
                     graph: Dict[str, Any]) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = [self.safety.build_loto_step(high_voltage=True)]
        raw_steps: List[str] = []
        if case_chunk:
            troubleshooting = self._extract_field(case_chunk["content"], "排查步骤")
            solution = self._extract_field(case_chunk["content"], "处理方案")
            for text in (troubleshooting, solution):
                if text:
                    raw_steps.extend([s.strip() for s in re.split(r"[①②③④⑤⑥⑦⑧⑨⑩]", text) if len(s.strip()) > 6])
        if not raw_steps:
            raw_steps = ["核对设备铭牌与故障代码，确认报警来源与复位条件",
                         "按点检标准测量三相电流、母线电压与绝缘电阻并记录",
                         "依据历史案例逐项排除，未查明原因不得强行送电"]
        for idx, action in enumerate(raw_steps[:5], start=2):
            steps.append({"step_order": idx, "is_safety_warning": False,
                          "warning_source": None, "action": action[:240]})
        steps.append({"step_order": len(steps) + 1, "is_safety_warning": True,
                      "warning_source": "电气安全红线十条.md 第7条",
                      "action": "全部作业完成后清点工具、拆除接地线、摘牌送电；未查明原因严禁盲目强送。"})
        return steps

    def _required_spares(self, state: AgentState, graph: Dict[str, Any],
                         case_chunk: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        spares = []
        for part in graph.get("spares", []):
            spares.append({"part_no": part.get("part_no"), "part_name": part.get("name"),
                           "quantity": 1, "bin_location": None, "stock_status": "PENDING_CHECK",
                           "data_status": part.get("data_status", "MOCK")})
        if not spares and case_chunk:
            text = case_chunk.get("content", "")
            for keyword, part_no, name in (
                    ("IGBT", "SP-INV-IGBT-03", "IGBT模块 FF450R12KE4"),
                    ("接触器", "SP-CONT-LC1D18M7AC220V", "交流接触器 LC1D18M7"),
                    ("熔断", "SP-INV-FUSE-01", "快速熔断器 690V 500A"),
                    ("编码器", "SP-ENC-E6B2CWZ6C1024PRNPN", "增量编码器 E6B2-CWZ6C")):
                if keyword in text:
                    spares.append({"part_no": part_no, "part_name": name, "quantity": 1,
                                   "bin_location": None, "stock_status": "PENDING_CHECK",
                                   "data_status": "MOCK"})
                    break
        return spares[:3]

    def _estimate(self, state: AgentState, fault_name: str) -> Dict[str, Any]:
        anomalies = state.fusion.get("anomalies", [])
        high_voltage = any(h in fault_name for h in HIGH_VOLTAGE_HINTS)
        urgent = "P1" if high_voltage or anomalies else "P2"
        hours = 2.5 if high_voltage else 1.5
        return {"estimated_hours": hours, "urgency_level": urgent,
                "assignee_skill_required": "高压电工持证" if high_voltage else "低压电工证"}

    def _score_confidence(self, state: AgentState,
                          diagnosis: Dict[str, Any]) -> tuple[float, Dict[str, Any]]:
        """置信度 = 检索相关性 + 图谱关联 + 现场数据一致性 + 证据完整性（可解释）。"""
        top_score = 0.0
        if state.retrieval.get("results"):
            top_score = min(1.0, state.retrieval["results"][0]["scores"]["final"] / 3.5)
        graph_hit = 1.0 if state.graph.get("results") else 0.0
        anomalies = state.fusion.get("anomalies", [])
        scada_status = state.scada.get("data_status", "MOCK")
        scada_ok = 1.0 if scada_status == "REAL" else (0.7 if scada_status == "MOCK" else 0.3)
        alignment = 1.0 if anomalies else 0.4
        evidence_count = len(diagnosis.get("evidence_sources", []))
        completeness = min(1.0, evidence_count / 4)
        safety_ok = 1.0 if state.safety.get("passed") else 0.3
        score = (0.28 * top_score + 0.24 * graph_hit + 0.18 * scada_ok +
                 0.14 * alignment + 0.10 * completeness + 0.06 * safety_ok)
        # 映射到 0.5~0.95，并经工业经验校准上限，避免"模型自报满分"
        calibrated = round(min(0.95, 0.48 + score * 0.5), 3)
        if not state.graph.get("results") and not anomalies:
            calibrated = min(calibrated, 0.74)
        breakdown = {
            "retrieval_relevance": round(top_score, 3),
            "graph_match": graph_hit, "scada_quality": scada_ok,
            "parameter_alignment": alignment, "evidence_completeness": round(completeness, 3),
            "safety_valid": safety_ok, "calibrated_score": calibrated,
            "formula": "0.48 + 0.5*(0.28*检索+0.24*图谱+0.18*SCADA质量+0.14*参数一致+0.10*证据完整+0.06*安全)",
        }
        return calibrated, breakdown

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------
    @staticmethod
    def _fault_name_from_chunk(chunk: Optional[Dict[str, Any]]) -> str:
        if not chunk:
            return "待现场确认的电气故障"
        heading = chunk.get("heading", "")
        return heading.split("｜")[-1] if "｜" in heading else heading[:40]

    @staticmethod
    def _extract_field(content: str, field_name: str) -> str:
        match = re.search(rf"\*\*{field_name}\*\*[：:]\s*(.+?)(?=\n-?\s*\*\*|\n###|\Z)", content, re.S)
        return match.group(1).strip() if match else ""

    def _step(self, state: AgentState, node: str) -> None:
        state.steps += 1
        state.current_node = node
        if state.steps > self.settings.max_graph_steps:
            raise RuntimeError(f"超过最大执行步数 {self.settings.max_graph_steps}，强制转人工")
        if state.tool_calls > self.settings.max_tool_calls:
            raise RuntimeError(f"超过最大工具调用次数 {self.settings.max_tool_calls}")

    def _checkpoint_path(self, session_id: str) -> Path:
        return self.checkpoint_dir / f"{session_id}.json"

    def _save_checkpoint(self, state: AgentState) -> None:
        JsonLite.write(self._checkpoint_path(state.session_id), state.to_dict())

    def _load_checkpoint(self, session_id: str) -> Optional[AgentState]:
        payload = JsonLite.read(self._checkpoint_path(session_id))
        if not payload:
            return None
        try:
            return AgentState(**payload)
        except TypeError:
            return None

    def _enqueue_review(self, state: AgentState, diagnosis: Dict[str, Any]) -> None:
        JsonLite.append_jsonl(self.settings.badcase_dir / "review_queue.jsonl", {
            "session_id": state.session_id, "trace_id": state.trace_id,
            "confidence": state.confidence, "device_id": state.device_id,
            "fault_code": diagnosis["fault_classification"].get("fault_code"),
            "reason": "LOW_CONFIDENCE", "status": "PENDING_REVIEW",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    def _write_memory(self, state: AgentState) -> None:
        """情景记忆写入（MongoDB 文档模拟），带设备/会话索引与时间戳。"""
        if not state.diagnosis:
            return
        self.docs.insert("agent_memory", {
            "memory_type": "episodic", "device_id": state.device_id,
            "session_id": state.session_id, "fault_code": state.diagnosis["fault_classification"].get("fault_code"),
            "summary": state.diagnosis["fault_classification"].get("fault_type"),
            "confidence": state.confidence, "source_type": "MEMORY",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    def recall_memory(self, device_id: str, limit: int = 5) -> List[Dict[str, Any]]:
        records = self.docs.find("agent_memory", limit=200, device_id=device_id)
        return list(reversed(records))[:limit]

    def resume_demo(self, session_id: str) -> Dict[str, Any]:
        state = self._load_checkpoint(session_id)
        if not state:
            return {"found": False, "session_id": session_id}
        return {"found": True, "session_id": session_id, "current_node": state.current_node,
                "steps": state.steps, "status": state.status,
                "confidence": state.confidence, "diagnosis_ready": bool(state.diagnosis)}


class SupervisorAgent:
    """Supervisor 多 Agent 编排：诊断 → 备件 → 派工，结构化 Handoff，最多 8 次。"""

    def __init__(self) -> None:
        self.agent = DiagnosisAgent()
        self.settings = get_settings()

    async def run(self, query: str, device_id: str = "EQ-PORT-CRANE-03",
                  site_id: Optional[str] = "East_China") -> Dict[str, Any]:
        from app.integrations.eam import EamClient
        from app.integrations.erp import ErpClient

        site_id = site_id or self.settings.site_default
        handoffs: List[Dict[str, Any]] = []
        diagnosis = await self.agent.run(query, device_id=device_id, site_id=site_id)
        if diagnosis.get("status") == "FAILED" or not diagnosis.get("fault_classification"):
            return {"status": "FAILED", "diagnosis": diagnosis, "handoffs": handoffs}

        # Handoff 1：诊断 Agent -> 备件 Agent（携带完整诊断 JSON 与证据链）
        handoffs.append({"from": "DiagnosisAgent", "to": "SpareAgent", "step": 1,
                         "context": {"diagnosis": diagnosis["fault_classification"],
                                     "spares": diagnosis["required_spares"],
                                     "confidence": diagnosis["confidence_score"]},
                         "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")})
        erp = ErpClient()
        requirements = [{"part_no": s["part_no"], "quantity": s.get("quantity", 1)}
                        for s in diagnosis["required_spares"] if s.get("part_no")]
        inventory = await erp.query_many(requirements, site_id) if requirements else {
            "items": [], "auto_dispatch_blocked": False, "shortage": [], "unknown": []}

        # Handoff 2：备件 Agent -> 派工 Agent（携带库存结论与安全资质要求）
        handoffs.append({"from": "SpareAgent", "to": "DispatchAgent", "step": 2,
                         "context": {"inventory_status": inventory.get("data_status"),
                                     "shortage": len(inventory.get("shortage", [])),
                                     "blocked": inventory.get("auto_dispatch_blocked"),
                                     "required_skill": diagnosis["estimated_hours_and_level"]["assignee_skill_required"]},
                         "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")})
        eam = EamClient()
        certificate = diagnosis["estimated_hours_and_level"]["assignee_skill_required"]
        skill = "变频器" if "变频" in str(diagnosis["fault_classification"].get("fault_type")) else "电机"
        dispatch = eam.match_technicians(site_id, certificate, skill,
                                         diagnosis["estimated_hours_and_level"]["urgency_level"])
        if len(handoffs) > self.settings.max_handoffs:
            return {"status": "FORCED_HUMAN_REVIEW", "reason": "Handoff 超限",
                    "diagnosis": diagnosis, "handoffs": handoffs}
        return {
            "status": "COMPLETED", "agent_mode": "multi",
            "diagnosis": diagnosis, "inventory": inventory, "dispatch": dispatch,
            "handoffs": handoffs, "handoff_count": len(handoffs),
            "supervisor_note": "诊断与备件结论由 Supervisor 汇总；库存未知或缺件时阻断自动派工",
        }
