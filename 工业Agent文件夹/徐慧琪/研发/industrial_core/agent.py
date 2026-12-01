"""基于真实检索证据的结构化诊断 Agent，支持安全中断和异常降级。"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from .knowledge import KnowledgeBase
from .repository import WorkOrderRepository
from .security import SafetyGuard


class DiagnosisAgent:
    """诊断编排类：检索、证据提取、LOTO 校验、六要素输出和持久化。"""

    def __init__(self, knowledge: KnowledgeBase, repository: WorkOrderRepository) -> None:
        self.knowledge = knowledge
        self.repository = repository

    @staticmethod
    def _trace_id() -> str:
        """每次调用创建唯一追踪号，贯穿响应与日志。"""
        return f"trc_{uuid.uuid4().hex[:20]}"

    def retrieve(self, query: str, top_k: int = 3, simulate_failure: bool = False) -> dict:
        """混合检索失败时显式降级，不返回过期缓存冒充本次结果。"""
        started = time.perf_counter()
        trace_id = self._trace_id()
        query = SafetyGuard.validate_query(query)
        if not 1 <= top_k <= 10:
            raise ValueError("top_k必须为1～10")
        if simulate_failure:
            return {"trace_id": trace_id, "query": query, "status": "DEGRADED", "degraded": True, "elapsed_ms": round((time.perf_counter() - started) * 1000, 3), "hits": [], "error": "模拟检索依赖不可用；已执行安全降级", "mode": "MOCK"}
        hits = self.knowledge.search(query, top_k)
        return {"trace_id": trace_id, "query": query, "status": "COMPLETED", "degraded": False, "elapsed_ms": round((time.perf_counter() - started) * 1000, 3), "hits": hits, "knowledge_version": self.knowledge.version, "cache": {"hits": self.knowledge.cache.hits, "misses": self.knowledge.cache.misses}, "mode": "MOCK"}

    def diagnose(self, payload: dict) -> dict:
        """从真实案例生成六要素；无证据、低置信或高风险均进入明确人工路径。"""
        started = time.perf_counter()
        trace_id = self._trace_id()
        query = SafetyGuard.validate_query(str(payload.get("query", "")))
        equipment_code = str(payload.get("equipment_code", "")).strip()
        if not 2 <= len(equipment_code) <= 80:
            raise ValueError("equipment_code长度必须为2～80个字符")
        base_id = str(payload.get("base_id", "BASE-A")).strip()
        diagnosis_id = f"D-{datetime.now(timezone.utc):%Y%m%d}-{uuid.uuid4().hex[:12]}"
        gate = SafetyGuard.evaluate_loto(query, str(payload.get("loto_permit_id", "")), list(payload.get("loto_steps", [])))
        if payload.get("simulate_failure"):
            result = self._degraded(diagnosis_id, trace_id, query, equipment_code, base_id, gate)
            result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 3)
            self.repository.save_diagnosis(result)
            return result
        hits = self.knowledge.search(query + " " + str(payload.get("fault_code", "")), 3)
        if not hits:
            result = self._no_evidence(diagnosis_id, trace_id, query, equipment_code, base_id, gate)
            result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 3)
            self.repository.save_diagnosis(result)
            return result
        primary = self.knowledge.get(hits[0]["case_id"])
        assert primary is not None
        high_severity = "P0" if gate["high_risk"] else "P1"
        safety = ["停电→验电→放电→挂接地线→挂牌上锁；谁挂牌、谁摘牌，严禁约时停送电"]
        if primary.prevention:
            safety.append(primary.prevention)
        repair_steps = ["停止设备并按现场规程执行安全隔离", primary.inspection or "由持证人员按设备手册排查", primary.solution or "根据排查结果由设备主管制定维修方案"]
        confidence = min(0.95, 0.5 + hits[0]["score"] * 0.45)
        interrupted = not gate["allowed"] or confidence < 0.65
        result = {
            "diagnosis_id": diagnosis_id,
            "trace_id": trace_id,
            "query": query,
            "equipment_code": equipment_code,
            "fault_code": str(payload.get("fault_code", "")),
            "base_id": base_id,
            "status": "INTERRUPTED" if interrupted else "COMPLETED",
            "confidence": round(confidence, 4),
            "six_elements": {
                "fault_classification": primary.title.split("｜", 1)[-1],
                "fault_location": equipment_code,
                "severity": high_severity,
                "root_cause": primary.root_cause or "案例未给出确定根因，需现场排查",
                "repair_steps": ["停止操作，由持证人员补齐作业票与LOTO确认后再诊断"] if not gate["allowed"] else repair_steps,
                "safety_precautions": safety,
            },
            "evidence": [{"case_id": hit["case_id"], "title": hit["title"], "score": hit["score"], "source": hit["source"], "content": hit["content"]} for hit in hits],
            "safety_gate": gate,
            "requires_approval": interrupted,
            "next_action": "补齐安全条件并转人工审核" if interrupted else "可按权限创建本地维修工单",
            "engine": "explainable-rule-agent-v1",
            "mode": "MOCK",
            "external_systems": {"SCADA": "NOT_RUN", "ERP": "NOT_RUN", "EAM": "NOT_RUN"},
            "knowledge_version": self.knowledge.version,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
        }
        self.repository.save_diagnosis(result)
        return result

    @staticmethod
    def _base_result(diagnosis_id: str, trace_id: str, query: str, equipment_code: str, base_id: str, gate: dict) -> dict:
        """构造降级与无证据分支的公共字段，保证 API 契约一致。"""
        return {
            "diagnosis_id": diagnosis_id, "trace_id": trace_id, "query": query,
            "equipment_code": equipment_code, "base_id": base_id, "fault_code": "",
            "evidence": [], "safety_gate": gate, "requires_approval": True,
            "engine": "explainable-rule-agent-v1", "mode": "MOCK",
            "external_systems": {"SCADA": "NOT_RUN", "ERP": "NOT_RUN", "EAM": "NOT_RUN"},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    def _degraded(self, diagnosis_id: str, trace_id: str, query: str, equipment_code: str, base_id: str, gate: dict) -> dict:
        """依赖故障时仅给安全建议，不使用缓存案例构造根因。"""
        result = self._base_result(diagnosis_id, trace_id, query, equipment_code, base_id, gate)
        result.update(
            status="DEGRADED", confidence=0.0,
            six_elements={"fault_classification": "依赖故障，待人工诊断", "fault_location": equipment_code, "severity": "P1", "root_cause": "检索依赖不可用，无法形成有证据的根因", "repair_steps": ["保持设备安全停机", "通知值班工程师并恢复知识检索依赖后重试"], "safety_precautions": ["不得盲目复位或强行送电"]},
            next_action="外部依赖恢复后重试；当前禁止自动建单",
        )
        return result

    def _no_evidence(self, diagnosis_id: str, trace_id: str, query: str, equipment_code: str, base_id: str, gate: dict) -> dict:
        """无检索证据时明确转人工，避免生成听起来合理但无来源的答案。"""
        result = self._base_result(diagnosis_id, trace_id, query, equipment_code, base_id, gate)
        result.update(
            status="INTERRUPTED", confidence=0.0,
            six_elements={"fault_classification": "证据不足", "fault_location": equipment_code, "severity": "P1", "root_cause": "知识库未检索到可验证案例", "repair_steps": ["补充设备型号、故障码、报警记录和现场测量值", "转设备工程师人工诊断"], "safety_precautions": ["保持安全状态，不执行无依据维修"]},
            next_action="补充信息并转人工审核；当前禁止自动建单",
        )
        return result
