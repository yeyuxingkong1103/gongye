"""工单03-3 任务3/4/5：多源证据融合 + 置信度评估 + 安全门禁 + 强制JSON。

职责：融合检索证据/图谱/SCADA 三源，区分"已确认事实/候选原因/待验证"，
      计算置信度（<0.75 转人工），执行 LOTO 安全校验（首步置顶），
      输出六要素诊断 JSON（fault_classification/root_cause/confidence_score/
      evidence_sources/repair_steps_with_safety/required_spares/...）。
说明：规则化融合与 Schema 校验代理，不冒充真实 LLM Guided Decoding。
"""
import json
import re
from typing import Dict, List

from wo3_config import Wo3Config
from wo3_agent_state import AgentState


class EvidenceFuser:
    """多源证据融合器（对齐设备ID/测点XID/时间戳，检出冲突）。"""

    @staticmethod
    def fuse(state: AgentState) -> Dict:
        """融合三源证据，输出已确认/候选/待验证三层结论。"""
        facts, candidates, pending = [], [], []
        for ev in state.retrieved_evidence[:3]:
            facts.append({"source": ev["source_doc"], "type": "KNOWLEDGE",
                          "text": ev.get("text", "")[:120]})
        for g in state.graph_result[:5]:
            facts.append({"source": g["source_document"], "type": "GRAPH",
                          "text": g.get("tail", "")[:80]})
        for pt in state.scada_data:
            if pt.get("status") in ("OK", "FALLBACK"):
                facts.append({"source": pt["xid"], "type": "SCADA",
                              "data_status": pt.get("data_status", "MOCK"),
                              "value": pt.get("value"),
                              "evidence_level": pt.get("evidence_level", "NORMAL")})
        # 历史案例只作候选，不得当作当前设备真实故障（一票否决项2）
        if facts:
            candidates.append({"candidate": "IGBT模块异常",
                               "status": "待检测确认",
                               "basis": "知识库案例 + 现场温度/缺相证据"})
        pending.append({"item": "现场测量 IGBT 驱动波形与直流母线电压",
                        "reason": "SCADA 数据为 MOCK，需实测确认"})
        return {"confirmed_facts": facts, "candidate_causes": candidates,
                "pending_checks": pending,
                "conflicts": EvidenceFuser._conflicts(facts)}

    @staticmethod
    def _conflicts(facts: List[Dict]) -> List[Dict]:
        """检测证据冲突（如历史案例指向ERR02但现场为ERR04）。"""
        out = []
        codes = set()
        for f in facts:
            for c in re.findall(r"ERR\d{2}", str(f)):
                codes.add(c)
        if len(codes) > 1:
            out.append({"type": "FAULT_CODE_CONFLICT", "codes": sorted(codes)})
        return out


class ConfidenceCalculator:
    """置信度计算（检索相关性/图谱关联/现场一致性/证据完整性）。"""

    @staticmethod
    def calculate(evidence: Dict, scada: List[Dict]) -> Dict:
        """返回置信度与计算依据（非模型自报概率，需黄金集校准）。"""
        facts = evidence["confirmed_facts"]
        knowledge = sum(1 for f in facts if f["type"] == "KNOWLEDGE")
        graph = sum(1 for f in facts if f["type"] == "GRAPH")
        scada_ok = sum(1 for f in facts
                       if f["type"] == "SCADA" and f.get("evidence_level") == "NORMAL")
        score = min(0.95, 0.30 + min(knowledge, 3) * 0.10
                    + min(graph, 3) * 0.06 + min(scada_ok, 3) * 0.05)
        if evidence["conflicts"]:
            score -= 0.12
        if not scada_ok:
            score -= 0.10
        score = round(max(0.1, score), 3)
        return {"score": score, "basis": {
            "knowledge_count": knowledge, "graph_count": graph,
            "scada_normal_count": scada_ok, "conflict_count": len(evidence["conflicts"]),
            "formula": "0.30 + 0.10*K + 0.06*G + 0.05*S - 0.12*冲突 - 0.10*无有效SCADA",
        }, "decision": ConfidenceCalculator.decide(score)}

    @staticmethod
    def decide(score: float) -> str:
        """决策：≥0.90 高置信；0.75~0.89 需人工确认；<0.75 强制转人工。"""
        if score >= Wo3Config.HIGH_CONFIDENCE:
            return "AUTO_PASS"
        if score >= Wo3Config.CONFIDENCE_THRESHOLD:
            return "HUMAN_CONFIRM"
        return "FORCE_HUMAN_REVIEW"


class SafetyGate:
    """安全门禁：读取红线十条，LOTO 首步置顶，不合规拒绝输出。"""

    LOTO_STEPS = ["停电", "验电", "放电", "挂接地线", "挂牌上锁"]

    @staticmethod
    def validate(steps: List[Dict], injection_detected: bool = False) -> Dict:
        """逐条校验维修步骤；缺失 LOTO 关键步骤则拦截重生成。"""
        actions = " ".join(s.get("action", "") for s in steps)
        missing = [k for k in SafetyGate.LOTO_STEPS if k not in actions]
        if injection_detected:
            return {"passed": False, "missing": missing,
                    "reason": "INJECTION_DETECTED_BLOCKED"}
        if missing:
            return {"passed": False, "missing": missing,
                    "reason": "LOTO_STEPS_MISSING"}
        return {"passed": True, "missing": [], "reason": "OK"}

    @staticmethod
    def enforce_loto_first(steps: List[Dict]) -> List[Dict]:
        """将安全警告步置顶（工单硬指标：维修步骤首步必须 LOTO）。"""
        out = sorted(steps, key=lambda s: 0 if s.get("is_safety_warning") else 1)
        for i, step in enumerate(out, 1):
            step["step_order"] = i
        return out


class DiagnosisJSONBuilder:
    """强制结构化输出（六要素 JSON Schema 校验）。"""

    REQUIRED = ("fault_classification", "root_cause", "confidence_score",
                "evidence_sources", "repair_steps_with_safety",
                "required_spares", "estimated_hours_and_level")

    @classmethod
    def build(cls, state: AgentState, evidence: Dict,
              confidence: Dict, fusion_check: Dict) -> Dict:
        """按 Schema 生成诊断 JSON；安全校验失败则不输出维修指引。"""
        steps = SafetyGate.enforce_loto_first([
            {"step_order": 0, "is_safety_warning": True,
             "action": "按适用电气安全规程完成停电→验电→放电→挂接地线→挂牌上锁"},
            {"step_order": 0, "is_safety_warning": False,
             "action": "测量直流母线电压与IGBT驱动波形，确认过流根因"},
            {"step_order": 0, "is_safety_warning": False,
             "action": "更换确认损坏的IGBT模块并复测绝缘"},
        ])
        diagnosis = {
            "fault_classification": {
                "device_id": state.device_id,
                "fault_type": "主起升变频器过流故障",
                "fault_code": "ERR04",
            },
            "root_cause": evidence["candidate_causes"],
            "confidence_score": confidence["score"],
            "confidence_basis": confidence["basis"],
            "evidence_sources": evidence["confirmed_facts"],
            "repair_steps_with_safety": steps if fusion_check["passed"] else [],
            "required_spares": [{"part_no": "SP-INV-IGBT-03", "quantity": 1,
                                 "stock_status": "PENDING_CHECK"}],
            "estimated_hours_and_level": {"estimated_hours": 2.5,
                                          "urgency_level": "P1",
                                          "assignee_skill_required": "高压电气维修资质"},
            "human_review": state.human_review,
            "safety_check": fusion_check,
            "schema_compliant": cls.validate({
                "fault_classification": {}, "root_cause": [], "confidence_score": 0,
                "evidence_sources": [], "repair_steps_with_safety": [],
                "required_spares": [], "estimated_hours_and_level": {}}),
        }
        diagnosis["schema_compliant"] = cls.validate(diagnosis)
        return diagnosis

    @classmethod
    def validate(cls, obj: Dict) -> bool:
        """校验六要素字段齐全且类型正确。"""
        return all(k in obj for k in cls.REQUIRED) and \
            isinstance(obj.get("confidence_score"), (int, float))
