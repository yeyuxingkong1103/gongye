"""
故障诊断结构化输出生成器。

诊断结果必须包含六个核心字段（工单05 的字段级校验口径）：
fault_classification / confidence_score / evidence_sources /
repair_steps_with_safety / required_spares / estimated_hours_and_level。

生成原则：
1. 结论只能来自检索证据、知识图谱与 SCADA 实测，不凭空生成故障原因；
2. 电气类故障的维修步骤强制包含 LOTO 五步，并逐条标注安全要求；
3. 证据冲突（现场报码与 SCADA 告警不一致）或数据缺失时降低置信度并转人工；
4. 置信度给出可解释的加减分项，便于复盘与评测。
"""
import re
from typing import Dict, List

from app import config
from app.agent.state import AgentState
from app.knowledge.graph_store import IndustrialGraph
from app.security.guard import LOTO_REQUIRED_CODES, LOTO_STEPS


class DiagnosisEngine:
    """把证据组装成可执行、可审计的诊断结论。"""

    def __init__(self, graph: IndustrialGraph) -> None:
        self.graph = graph

    def build(self, state: AgentState) -> Dict:
        """生成六字段结构化诊断。"""
        code = state.fault_code.upper()
        device = self.graph.get_device(state.device_no)
        info = self.graph.get_code(code) if code else {}
        if not code or not info:
            return self._unknown(state, device, code)
        case_chunk = self._best_case(state.evidence)
        symptom, checks, root_cause, solution = self._parse_case(case_chunk)
        if not checks:
            for item in state.evidence:
                _s, more_checks, _r, _sol = self._parse_case(item)
                if len(more_checks) > len(checks):
                    checks = more_checks
                symptom = symptom or _s
                solution = solution or _sol
                if len(checks) >= 3:
                    break
        confidence, breakdown, handover, reason = self._confidence(state, code, info, case_chunk)

        structured = {
            "fault_code": code,
            "fault_classification": {
                "category": info.get("name", "待确认"),
                "equipment_type": device.get("equipment_type", "未识别"),
                "component": device.get("component", "未识别"),
                "severity": info.get("severity", "P2"),
                "symptom": symptom,
                "root_causes": [c["candidate"] for c in state.graph_causes][:4],
            },
            "confidence_score": confidence,
            "confidence_breakdown": breakdown,
            "evidence_sources": self._evidence_sources(state, case_chunk),
            "repair_steps_with_safety": self._steps(code, checks, solution),
            "required_spares": self._spares(state, code),
            "estimated_hours_and_level": self._estimate(info, state),
            "handover_required": handover,
            "handover_reason": reason,
            "device_no": state.device_no,
            "device_name": device.get("device_name", state.device_no or "未指定设备"),
            "base": device.get("base", state.base),
            "data_status": state.scada.get("data_status", "MISSING"),
            "route": state.route,
            "model": state.model,
            "_model": state.model,
        }
        return structured

    def _unknown(self, state: AgentState, device: Dict, code: str) -> Dict:
        """未识别故障码：不猜测原因，给出补全信息与转人工建议。"""
        steps = [
            {"step": 1, "action": "补充设备编号、故障短代码、报警信息与现场现象（声音/温度/报警灯）",
             "safety": "信息不足时禁止盲拆、盲换件"},
            {"step": 2, "action": "由值班工程师现场确认设备状态，必要时隔离能量并设置警戒",
             "safety": "涉及电气作业须按两票制度执行"},
            {"step": 3, "action": "信息补全后重新发起诊断，或转专家远程审核",
             "safety": "未查明原因不得试送电"},
        ]
        return {
            "fault_code": code or "UNKNOWN",
            "fault_classification": {
                "category": "待确认", "equipment_type": device.get("equipment_type", "未识别"),
                "component": device.get("component", "未识别"), "severity": "P3",
                "symptom": state.question[:120], "root_causes": [],
            },
            "confidence_score": 0.32,
            "confidence_breakdown": {"base": 0.32, "reason": "未识别到故障短代码"},
            "evidence_sources": self._evidence_sources(state, {}),
            "repair_steps_with_safety": steps,
            "required_spares": [],
            "estimated_hours_and_level": {"hours": 1.0, "level": "值班工程师",
                                          "basis": "信息补全与现场确认"},
            "handover_required": True,
            "handover_reason": "未识别故障码，信息不足，转人工确认",
            "device_no": state.device_no,
            "device_name": device.get("device_name", state.device_no or "未指定设备"),
            "base": device.get("base", state.base), "data_status": state.scada.get("data_status", "MISSING"),
            "route": state.route, "model": state.model, "_model": state.model,
        }

    # ---------- 证据解析 ----------
    @staticmethod
    def _best_case(evidence: List[Dict]) -> Dict:
        """优先选“排查步骤/处置”章节，其次案例块，最后最高分证据。"""
        for keyword in ("排查步骤", "处置要点", "处置"):
            for item in evidence:
                if keyword in item.get("section", ""):
                    return item
        for item in evidence:
            if "案例" in item.get("section", ""):
                return item
        return evidence[0] if evidence else {}

    @staticmethod
    def _parse_case(chunk: Dict) -> tuple:
        """从五段式案例或“排查步骤”章节中抽取现象、步骤、原因与处理方案。"""
        content = chunk.get("content", "")
        if not content:
            return "", [], "", ""

        def bold(label: str) -> str:
            match = re.search(rf"[-*]\s*\*\*{label}\*\*[：:]\s*(.+)", content)
            return match.group(1).strip() if match else ""

        def listed(keyword: str, limit: int = 6) -> list:
            """抽取某章节下的编号/项目列表，兼容 1. / ① / - 三种写法。"""
            capture, out = False, []
            for line in content.splitlines():
                if keyword in line and re.match(r"^\s*#", line):
                    capture = True
                    continue
                if capture:
                    if re.match(r"^\s*#{1,4}\s", line) and keyword not in line:
                        break
                    item = re.match(r"^\s*(?:[-*]|\d+[.、)]|[①②③④⑤⑥⑦⑧⑨⑩])\s*(.+)", line)
                    if item:
                        text = item.group(1).strip()
                        if len(text) > 4:
                            out.append(text)
                    if len(out) >= limit:
                        break
            return out

        checks = listed("排查步骤")
        if not checks and ("排查" in chunk.get("section", "")):
            # 分块本身就是“现场排查步骤”章节时，直接抽取其中的编号项
            for line in content.splitlines():
                item = re.match(r"^\s*(?:\d+[.、)]|[①②③④⑤⑥⑦⑧⑨⑩])\s*(.+)", line)
                if item and len(item.group(1).strip()) > 4:
                    checks.append(item.group(1).strip())
        if not checks:
            raw = bold("排查步骤")
            checks = [s.strip() for s in re.split(r"[①②③④⑤⑥⑦⑧⑨⑩]", raw) if len(s.strip()) > 4]
        solution = bold("处理方案") or "；".join(listed("处置要点", 3)[:2])
        symptom = bold("现象") or bold("典型现象")
        return symptom, checks[:5], bold("根本原因"), solution

    def _evidence_sources(self, state: AgentState, case_chunk: Dict) -> List[Dict]:
        """证据来源：区分知识库、图谱、SCADA，禁止把模型推理当证据。"""
        sources: List[Dict] = []
        for item in state.evidence[:4]:
            sources.append({"type": item.get("level", "KNOWLEDGE"), "source": item.get("source", ""),
                            "section": item.get("section", ""),
                            "detail": item.get("content", "")[:160]})
        if state.scada and state.scada.get("status") == "OK":
            sources.append({"type": "SCADA_" + state.scada.get("data_status", "MOCK"),
                            "source": "Scada-LTS", "section": state.device_no,
                            "detail": state.scada.get("summary", "")})
        return sources

    # ---------- 维修步骤 ----------
    def _steps(self, code: str, checks: List[str], solution: str) -> List[Dict]:
        """生成带安全要求的步骤；电气类强制 LOTO 前置。"""
        steps: List[Dict] = []
        if code in LOTO_REQUIRED_CODES:
            steps.append({"step": 1, "action": "办理检修作业票；执行停电→验电→放电→挂接地线→挂牌上锁（LOTO）",
                          "safety": "必须断开上一级电源；验电器校验有效并逐相验电；谁挂牌谁摘牌"})
        base_idx = len(steps)
        for i, text in enumerate(checks[:4], start=1):
            steps.append({"step": base_idx + i, "action": text,
                          "safety": "停电挂牌后测量；禁止带电插拔或短接保护回路"})
        if solution:
            steps.append({"step": len(steps) + 1, "action": solution,
                          "safety": "更换件须与原型号一致；力矩紧固并做防松标记"})
        steps.append({"step": len(steps) + 1, "action": "修复后空载试运行，核对电流、温度、振动与报警，填写维修记录",
                      "safety": "试车须由持证人员监护，异常立即急停并隔离"})
        return steps

    # ---------- 备件 ----------
    def _spares(self, state: AgentState, code: str) -> List[Dict]:
        """所需备件：优先 ERP 查询结果，缺失时给出图谱映射与人工核对提示。"""
        out = []
        for item in state.spares:
            out.append({"name": item.get("name", ""), "model": item.get("model", ""),
                        "part_no": item.get("part_no", ""), "stock": item.get("stock", 0),
                        "safety_stock": item.get("safety_stock", 0), "unit": item.get("unit", ""),
                        "quantity": item.get("quantity", 1),
                        "status": "在库" if int(item.get("stock", 0)) > 0 else "缺货"})
        if not out and code:
            for item in self.graph.spares_for(code):
                out.append({"name": item.get("name", ""), "model": "", "part_no": item.get("part_no", ""),
                            "stock": None, "quantity": item.get("quantity", 1), "status": "待ERP确认"})
        return out

    # ---------- 工时与等级 ----------
    @staticmethod
    def _estimate(info: Dict, state: AgentState) -> Dict:
        """按严重度估算工时与人员等级；缺货时提示采购周期影响。"""
        severity = info.get("severity", "P2")
        table = {"P0": (6.0, "高级技师 + 电气工程师 + 安全监护"),
                 "P1": (4.0, "高级维修技师"),
                 "P2": (2.0, "维修技师"),
                 "P3": (1.0, "维修技师")}
        hours, level = table.get(severity, (2.0, "维修技师"))
        if state.scada.get("degraded"):
            hours += 1.0
        return {"hours": hours, "level": level,
                "basis": f"按严重度 {severity} 基准工时 + 现场核验；缺货需叠加采购周期"}

    # ---------- 置信度 ----------
    def _confidence(self, state: AgentState, code: str, info: Dict, case_chunk: Dict) -> tuple:
        """可解释的置信度打分。"""
        if not code or code == "UNKNOWN":
            return 0.32, {"base": 0.32, "reason": "未识别到故障短代码"}, True, "未识别故障码，信息不足，转人工确认"
        score = 0.52
        breakdown = {"base": 0.52}
        if info:
            score += 0.10
            breakdown["图谱命中故障码"] = 0.10
        if case_chunk and code.lower() in (case_chunk.get("metadata", {}).get("fault_codes", "").lower()
                                           or case_chunk.get("content", "").lower()):
            score += 0.10
            breakdown["知识库案例匹配"] = 0.10
        if len(state.evidence) >= 3:
            score += 0.06
            breakdown["多源证据"] = 0.06
        if state.scada.get("status") == "OK" and not state.scada.get("degraded"):
            score += 0.10
            breakdown["SCADA 可用"] = 0.10
            codes = {str(a.get("code", "")).upper() for a in state.scada.get("alarms", [])}
            if codes and code not in codes:
                score -= 0.12
                breakdown["告警与报码冲突"] = -0.12
            elif state.scada.get("anomalies"):
                score += 0.05
                breakdown["测点越限佐证"] = 0.05
        else:
            score -= 0.16
            breakdown["SCADA 数据缺失"] = -0.16
        if len(state.question) < 8:
            score -= 0.10
            breakdown["描述过短"] = -0.10
        score = round(max(0.30, min(0.95, score)), 2)
        handover = score < config.CONFIDENCE_REVIEW_THRESHOLD
        reason = "置信度低于阈值，转人工复核" if handover else ""
        if "告警与报码冲突" in breakdown:
            reason = "SCADA 活跃告警与现场报码不一致，需人工核对后处置"
        return score, breakdown, handover, reason
