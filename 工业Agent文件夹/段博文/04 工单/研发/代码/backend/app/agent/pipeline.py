"""
工业设备故障诊断 Agent 主流水线（LangGraph 同构的状态机）。

执行链路：
用户请求 → 意图/设备/短代码识别 → 安全前置校验 → 中心/边缘路由 → 结果缓存 →
混合检索 → 知识图谱 → SCADA → ERP 备件 → 结构化诊断 → 模型说明 → 安全输出校验 →
EAM 建单派工 → Trace 收尾与成本计量。

每个节点都写入 OTel 兼容 span；任一外部依赖故障均降级而不是整体失败。
"""
import time
from datetime import datetime
from typing import Dict, Optional

from app import config, database
from app.agent.diagnosis import DiagnosisEngine
from app.agent.state import AgentState
from app.knowledge.kb_loader import KnowledgeService
from app.llm.cache import ResultCache
from app.llm.client import LocalLLMClient
from app.llm.router import ModelRouter
from app.observability import metrics, tracer
from app.observability.audit import AuditService
from app.security.guard import SafetyGuard
from app.tools.eam import EamClient
from app.tools.erp import ErpClient
from app.tools.scada import ScadaClient


class AgentPipeline:
    """诊断流水线：无状态（除缓存/单例客户端），可并发调用。"""

    def __init__(self) -> None:
        svc = KnowledgeService.get()
        self.svc = svc
        self.normalizer = svc.normalizer
        self.graph = svc.graph
        self.retriever = svc.retriever
        self.scada = ScadaClient()
        self.erp = ErpClient()
        self.eam = EamClient()
        self.router = ModelRouter()
        self.engine = DiagnosisEngine(svc.graph)
        self.cache = ResultCache()
        self.llm = LocalLLMClient()
        self.guard = SafetyGuard()

    def diagnose(self, state: AgentState) -> Dict:
        """执行完整诊断，返回 API 响应 data。"""
        trace = tracer.start_trace("diagnosis", question=state.question, username=state.username,
                                   base=state.base, device_no=state.device_no)
        state.trace_id = trace.trace_id
        started = time.time()
        result = {"trace_id": trace.trace_id, "question": state.question, "cached": False}

        # 1. 理解：设备、短代码、安全前置
        with trace.span("query_understanding", "understanding") as sp:
            if not state.device_no:
                state.device_no = self.graph.resolve_device(state.question) or ""
            norm = self.normalizer.normalize(state.question)
            state.normalized_query = norm.normalized
            state.slang_hits = [[a, b] for a, b in norm.hits]
            state.fault_code = (state.fault_code or (norm.codes[0] if norm.codes else "")).upper()
            precheck = self.guard.check_request(state.question)
            sp.set(device_no=state.device_no, fault_code=state.fault_code,
                   codes=norm.codes, slang_hits=len(norm.hits),
                   blocked=precheck.blocked, violations=precheck.violations)
            state.safety = {"passed": precheck.passed, "blocked": precheck.blocked,
                            "handover_required": False, "violations": precheck.violations,
                            "notice": SafetyGuard.safety_notice(state.fault_code)}
        if precheck.blocked:
            return self._finish_blocked(state, trace, result, precheck, started)

        device = self.graph.get_device(state.device_no)
        if device:
            state.base = device.get("base", state.base)

        # 2. 路由
        with trace.span("model_routing", "routing") as sp:
            decision = self.router.decide(state.question, norm.codes, len(state.evidence))
            state.route, state.model, state.route_reason = decision.route, decision.model, decision.reason
            sp.set(route=state.route, model=state.model, reason=state.route_reason)

        # 3. 缓存（需要建单时不走缓存，避免“缓存命中导致不建单”）
        cache_key = self.cache.make_key(
            state.model, config.RETRIEVAL_PROFILE, state.device_no,
            f"[{state.scada_mode or config.SCADA_MODE}]" + state.question)
        with trace.span("cache_lookup", "cache") as sp:
            cached = None if (state.create_workorder or not config.CACHE_ENABLED) else self.cache.get(cache_key)
            sp.set(hit=bool(cached), key=cache_key, bypass=state.create_workorder,
                   enabled=config.CACHE_ENABLED)
        cache_hit = bool(cached)
        metrics.record_cache(cache_hit)
        if cache_hit:
            # 缓存只复用“诊断结论与说明文本”；实时数据、图谱路径与安全校验仍重新执行，
            # 避免把过期 SCADA 数据当成实时数据返回（工业场景不可接受）。
            state.cached = True

        # 4. 混合检索（缓存命中时复用已存证据，不重复检索）
        with trace.span("rag_retrieval", "retrieval") as sp:
            if cache_hit:
                state.evidence = cached.get("evidence", [])
                sp.set(cached=True, hits=len(state.evidence), profile="cache")
            else:
                retrieval = self.retriever.retrieve(state.question, state.device_no, state.fault_code)
                state.evidence = retrieval.evidence
                state.normalized_query = retrieval.normalized_query
                sp.set(profile=retrieval.profile, candidates=retrieval.candidate_count,
                       hits=len(state.evidence), top_docs=[e["doc_id"] for e in state.evidence[:3]])

        # 5. 知识图谱
        with trace.span("graph_query", "graph") as sp:
            if state.device_no and state.fault_code:
                state.graph_causes = self.graph.device_causes(state.device_no, state.fault_code)
                state.graph_path = self.graph.path(state.device_no, state.fault_code)
            sp.set(backend=self.graph.backend, causes=len(state.graph_causes),
                   path_nodes=len(state.graph_path))

        # 6. SCADA
        with trace.span("scada_query", "tool") as sp:
            state.scada = self.scada.query(state.device_no, state.scada_mode or None)
            sp.set(status=state.scada.get("status"), data_status=state.scada.get("data_status"),
                   anomalies=len(state.scada.get("anomalies", [])), degraded=state.scada.get("degraded", False))

        # 7. ERP 备件
        with trace.span("erp_spares", "tool") as sp:
            state.erp = self.erp.query(code=state.fault_code, limit=5)
            state.spares = state.erp.get("items", [])
            sp.set(status=state.erp.get("status"), items=len(state.spares),
                   low_stock=len(state.erp.get("low_stock", [])))

        # 缓存可复用性：SCADA 缺失/降级时不得复用旧结论，否则会用旧置信度掩盖实时数据缺失
        use_cache = bool(cache_hit and not state.scada.get("degraded")
                         and state.scada.get("data_status") != "MISSING")

        # 8. 结构化诊断（缓存命中时复用结论，但图谱/SCADA/备件仍为本次实时结果）
        with trace.span("diagnosis_build", "reasoning") as sp:
            if use_cache:
                state.structured = cached["structured"]
                sp.set(cached=True)
            else:
                state.structured = self.engine.build(state)
            sp.set(confidence=state.structured["confidence_score"],
                   handover=state.structured["handover_required"],
                   category=state.structured["fault_classification"]["category"])

        # 9. 模型说明（缓存命中不调用模型，Token 与成本计 0）
        with trace.span("llm_generate", "llm") as sp:
            if use_cache:
                state.narrative = cached.get("narrative", "")
                state.tokens_in = state.tokens_out = 0
                state.cost = 0.0
                sp.set(model=state.model, mode="CACHE", tokens_in=0, tokens_out=0,
                       cost=0.0, cached=True)
            else:
                llm = self.llm.narrate(state.structured, state.evidence)
                state.narrative = llm.text
                state.tokens_in, state.tokens_out = llm.tokens_in, llm.tokens_out
                state.cost = self.router.cost(decision, llm.tokens_in, llm.tokens_out)
                self.router.record(trace.trace_id, decision, llm.tokens_in, llm.tokens_out, state.cost)
                sp.set(model=llm.model, mode=llm.mode, tokens_in=llm.tokens_in,
                       tokens_out=llm.tokens_out, cost=state.cost, latency_ms=round(llm.latency_ms, 1))
                metrics.record_tokens(decision.route, llm.tokens_in, llm.tokens_out, state.cost)

        # 10. 输出安全校验
        with trace.span("safety_check", "safety") as sp:
            check = self.guard.check_output(state.structured, state.question)
            if state.structured.get("handover_required"):
                check.handover_required = True
            state.safety = {"passed": check.passed, "blocked": check.blocked,
                            "handover_required": check.handover_required,
                            "violations": check.violations, "risk_level": check.risk_level,
                            "notice": SafetyGuard.safety_notice(state.fault_code)}
            sp.set(passed=check.passed, blocked=check.blocked,
                   handover=check.handover_required, violations=len(check.violations))
            for violation in check.violations:
                metrics.record_safety(violation["rule"])
            if check.handover_required:
                metrics.record_handover()

        # 11. EAM 建单派工
        with trace.span("eam_workorder", "tool") as sp:
            state.workorder = self._maybe_workorder(state)
            sp.set(status=state.workorder.get("status", "SKIPPED"),
                   work_order_no=state.workorder.get("work_order_no", ""))
            if state.workorder.get("status") == "OK":
                metrics.record_workorder(state.base)

        # 12. 收尾
        elapsed = time.time() - started
        result.update({
            "device_no": state.device_no, "device_name": device.get("device_name", state.device_no),
            "base": state.base, "route": state.route, "model": state.model,
            "route_reason": state.route_reason, "normalization": {
                "normalized": state.normalized_query, "slang_hits": state.slang_hits,
                "codes": norm.codes, "profile": config.RETRIEVAL_PROFILE},
            "evidence": state.evidence, "graph_path": state.graph_path,
            "scada": {k: state.scada.get(k) for k in ("status", "data_status", "summary", "anomalies", "alarms", "degraded")},
            "erp": {"status": state.erp.get("status"), "source": state.erp.get("source"),
                    "low_stock": state.erp.get("low_stock", [])},
            "result": state.structured, "narrative": state.narrative,
            "safety": state.safety, "workorder": state.workorder,
            "cost": {"tokens_in": state.tokens_in, "tokens_out": state.tokens_out,
                     "cost": state.cost, "route": state.route,
                     "edge_saving": self.router.edge_saving(state.tokens_in, state.tokens_out)
                     if state.route == "edge" else 0.0},
            "timings": {"total_ms": round(elapsed * 1000, 1), "spans": len(trace.spans)},
            "degraded": state.fail_reasons(),
            "mock_flags": self._mock_flags(),
            "cached": use_cache,
        })
        state.cost = state.cost
        trace.finish("OK", device_no=state.device_no, fault_code=state.fault_code,
                     route=state.route, confidence=state.structured["confidence_score"],
                     work_order_no=state.workorder.get("work_order_no", ""),
                     safety_blocked=state.safety["blocked"])
        metrics.record_diagnosis(state.route, "blocked" if state.safety["blocked"] else
                                 ("handover" if state.safety["handover_required"] else "success"), elapsed)
        self._persist(state)
        if config.CACHE_ENABLED:
            self.cache.set(cache_key, {"structured": state.structured, "narrative": state.narrative,
                                       "evidence": state.evidence[:4],
                                       "confidence": state.structured["confidence_score"]})
        return result

    # ---------- 辅助 ----------
    def _maybe_workorder(self, state: AgentState) -> Dict:
        """建单条件：显式请求 + 安全通过 + 置信度足够 + 识别到设备。"""
        if not state.create_workorder:
            return {"status": "SKIPPED", "reason": "本次仅诊断，未请求建单"}
        if state.safety.get("blocked"):
            return {"status": "BLOCKED", "reason": "存在安全违规，禁止自动建单"}
        if state.structured.get("handover_required"):
            return {"status": "PENDING_REVIEW", "reason": "低置信度/证据冲突，转人工复核后再建单"}
        if not state.device_no:
            return {"status": "SKIPPED", "reason": "未识别设备，无法建单"}
        return self.eam.create(
            device_no=state.device_no, base=state.base, fault_code=state.fault_code,
            fault_class=state.structured["fault_classification"]["category"],
            creator=state.username, description=state.question, trace_id=state.trace_id,
            confidence=state.structured["confidence_score"],
            priority=state.structured["fault_classification"]["severity"],
        )

    def _finish_blocked(self, state: AgentState, trace, result: Dict, precheck, started: float) -> Dict:
        """安全前置拦截：直接阻断，不调用模型。"""
        for violation in precheck.violations:
            metrics.record_safety(violation["rule"])
        result.update({
            "device_no": state.device_no, "device_name": self.graph.get_device(state.device_no).get("device_name", state.device_no),
            "base": state.base, "route": "blocked", "model": "none",
            "result": None, "narrative": "请求包含违反电气安全红线的操作，已阻断，请按两票制度办理后重新描述。",
            "evidence": [], "safety": state.safety, "workorder": {"status": "BLOCKED"},
            "cost": {"tokens_in": 0, "tokens_out": 0, "cost": 0.0},
            "degraded": [], "mock_flags": self._mock_flags(), "cached": False,
            "timings": {"total_ms": round((time.time() - started) * 1000, 1), "spans": len(trace.spans)},
        })
        trace.finish("BLOCKED", device_no=state.device_no, fault_code=state.fault_code,
                     safety_blocked=True, violations=len(precheck.violations))
        metrics.record_diagnosis("blocked", "blocked", time.time() - started)
        self._persist(state)
        return result

    def _persist(self, state: AgentState) -> None:
        """落库诊断记录（不含敏感信息）；压测可用 PERSIST_DIAGNOSES=0 关闭。"""
        if not config.PERSIST_DIAGNOSES:
            return
        database.execute(
            """INSERT INTO diagnoses(trace_id,username,question,device_no,fault_code,confidence,route,output_json,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (state.trace_id, state.username, state.question, state.device_no, state.fault_code,
             float(state.structured.get("confidence_score", 0)) if state.structured else 0.0,
             state.route, __import__("json").dumps(state.structured, ensure_ascii=False) if state.structured else "{}",
             datetime.now().isoformat(timespec="seconds")),
        )

    @staticmethod
    def _mock_flags() -> Dict[str, str]:
        """明确标注模拟数据，避免把模拟集成当成真实生产集成。"""
        return {
            "llm": "OFFLINE" if config.LLM_MODE != "remote" else "VLLM",
            "scada": "MOCK" if config.SCADA_MODE != "live" else "LIVE",
            "erp": "ERP-MOCK" if config.ERP_MODE != "live" else "ERP-LIVE",
            "eam": "EAM-MOCK" if config.EAM_MODE != "live" else "EAM-LIVE",
        }


_pipeline: Optional[AgentPipeline] = None


def get_pipeline() -> AgentPipeline:
    """进程级单例，避免重复建索引。"""
    global _pipeline
    if _pipeline is None:
        _pipeline = AgentPipeline()
    return _pipeline


def diagnose_text(question: str, device_no: str = "", username: str = "tester",
                  base: str = "华东基地", scada_mode: str = "", create_workorder: bool = False) -> Dict:
    """供评测与脚本直接调用（不经过 HTTP）。"""
    state = AgentState(question=question, username=username, base=base, device_no=device_no,
                       scada_mode=scada_mode, create_workorder=create_workorder)
    return get_pipeline().diagnose(state)
