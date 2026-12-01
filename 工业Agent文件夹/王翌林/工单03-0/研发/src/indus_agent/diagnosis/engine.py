# -*- coding: utf-8 -*-
"""任务1/3/4/5：工业故障诊断 Agent 主流程（状态机 + 多源证据融合）。

工作流（与 LangGraph StateGraph 等价，节点可条件跳转、可检查点恢复）：
  ingest → rewrite → retrieve → graph → scada → reason → safety → confidence
        → human_review(条件) → output
状态字段覆盖 session_id/设备/Query/证据/图谱/SCADA/结论/置信度/安全/节点/审核，
并用 step/tool 计数防止无限循环（≤20 步 / ≤15 次工具调用）。
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.schema import validate
from ..common.storage import DocStore, json_write
from ..common.text import extract_fault_code
from .confidence import ConfidenceEngine
from .output import assemble_payload
from .safety import SafetyRuleEngine
from .scada import ScadaClient

XIDS = [
    "DP_INVERTER_01_CURRENT_U", "DP_INVERTER_01_CURRENT_V", "DP_INVERTER_01_CURRENT_W",
    "DP_INVERTER_01_DC_VOLT", "DP_INVERTER_01_FREQ", "DP_INVERTER_01_TEMP",
    "DP_MOTOR_01_CURRENT_U", "DP_MOTOR_01_CURRENT_V", "DP_MOTOR_01_CURRENT_W",
    "DP_MOTOR_01_BEARING_TEMP", "DP_MOTOR_01_VIBRATION",
]


class DiagnosisEngine:
    """单 Agent 诊断引擎。"""

    def __init__(self, retriever, graph, scada: Optional[ScadaClient] = None,
                 session_dir: Optional[Path] = None) -> None:
        self.retriever = retriever
        self.graph = graph
        self.scada = scada or ScadaClient()
        self.safety = SafetyRuleEngine()
        self.confidence = ConfidenceEngine()
        self.items = [json.loads(x) for x in
                      (CONFIG.INDEX_DIR / "knowledge_items.jsonl").read_text(encoding="utf-8").splitlines()
                      if x.strip()]
        self.item_by_section = {i["section"]: i for i in self.items}
        self.item_by_id = {i["item_id"]: i for i in self.items}
        self.doc_paths = {}
        try:
            manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
            self.doc_paths = {a["doc_id"]: a["path"] for a in manifest["assets"]}
        except Exception:
            pass
        self.session_dir = Path(session_dir or (CONFIG.STORE_DIR / "sessions"))
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.store = DocStore()

    # ---------------- 主入口 ----------------
    def diagnose(self, query: str, session_id: Optional[str] = None,
                 role: str = "technician", checkpoint: bool = True) -> Dict:
        """同步入口（CLI/评测用）。"""
        try:
            asyncio.get_running_loop()
            raise RuntimeError("事件循环中请使用 await diagnose_async()")
        except RuntimeError as exc:
            if "事件循环" in str(exc):
                raise
            return asyncio.run(self.diagnose_async(query, session_id, role, checkpoint))

    async def diagnose_async(self, query: str, session_id: Optional[str] = None,
                             role: str = "technician", checkpoint_flag: bool = True) -> Dict:
        sid = session_id or f"S-{int(time.time() * 1000)}"
        state: Dict = {
            "session_id": sid, "raw_query": query, "role": role, "node": "ingest",
            "device_id": "EQ-PORT-CRANE-03", "normalized_query": "", "evidence": [],
            "graph": {}, "scada": {}, "candidates": [], "confidence": 0.0,
            "safety": {}, "human_review": {"required": False, "status": "NOT_REQUIRED"},
            "steps": 0, "tool_calls": 0, "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        self._save_state(state)
        # 1) Query 智能改写（含注入剥离）
        state["node"] = "rewrite"
        rw = self.retriever.jargon.rewrite_cached(query)
        state["normalized_query"] = rw.normalized
        state["rewrite"] = rw.to_dict()
        state["injections"] = rw.injections
        self._tick(state)
        # 2) 混合检索
        state["node"] = "retrieve"
        search = self.retriever.search(query)
        state["retrieval"] = search
        state["evidence"] = search["top3"]
        self._tick(state)
        # 3) 故障码与设备识别
        code = self._pick_fault_code(rw.candidates, query, search["top3"])
        state["fault_code"] = code
        if "EQ-" in query.upper():
            state["device_id"] = next((t for t in query.upper().replace("，", " ").split()
                                       if t.startswith("EQ-")), state["device_id"])
        # 4) 图谱检索
        state["node"] = "graph"
        facts = self.graph.fault_facts(code) if code else {"found": False, "causes": [], "measures": [], "spares": [], "safety": [], "paths": []}
        state["graph"] = facts
        self._tick(state)
        # 5) SCADA 实时数据（异步并发 + 降级）
        state["node"] = "scada"
        points = await self.scada.query_points(XIDS)
        alarms = await self.scada.active_alarms()
        state["scada"] = {"points": points, "alarms": alarms}
        self._tick(state, tool=True)
        # 6) 多源证据融合与根因推理
        state["node"] = "reason"
        reasoning = self._reason(state, rw, search)
        state.update(reasoning)
        self._tick(state)
        # 7) 安全红线校验（LOTO 首步 + 违规拦截）
        state["node"] = "safety"
        high_risk = self.safety.is_high_risk(query, code)
        steps = self.safety.enforce(state["repair_steps"], "电气安全红线十条.md 第3条")
        certs = ["高压电工证"] if high_risk else ["低压电工证"]
        check = self.safety.validate_repair_steps(steps, high_risk, certs)
        check["injection_blocked"] = rw.injections
        state["safety"] = check
        state["repair_steps"] = steps
        self._tick(state)
        # 8) 置信度与人工审核决策
        state["node"] = "confidence"
        conf = self._confidence(state, high_risk)
        state["confidence_detail"] = conf
        state["confidence"] = conf["score"]
        state["human_review"] = {
            "required": conf["strategy"] == "manual_review",
            "status": "PENDING" if conf["strategy"] == "manual_review" else "NOT_REQUIRED",
            "reason": ("置信度低于阈值，必须人工审核" if conf["strategy"] == "manual_review"
                       else "置信度达标，允许自动派工（仍需主管确认）"),
        }
        self._tick(state)
        # 9) 结构化输出
        state["node"] = "output"
        payload = self._assemble(state)
        state["result"] = payload
        self._save_state(state)
        if checkpoint_flag:
            self.store.put("diagnosis_sessions", sid, state)
        return state

    # ---------------- 推理 ----------------
    def _pick_fault_code(self, candidates: List[str], query: str, hits: List[Dict]) -> str:
        # 优先级：用户明确说出的短码 > Top1 片段携带的短码 > 黑话归一化候选
        # （避免用 Top2/Top3 的通用码覆盖 Top1 的具体故障，导致根因串案）
        code = extract_fault_code(query)
        if code:
            return code
        for c in (hits[0].get("fault_codes", []) if hits else []):
            return c
        for c in candidates:
            if self.graph.fault_facts(c).get("found"):
                return c
        return ""

    def _reason(self, state: Dict, rw, search: Dict) -> Dict:
        facts = state["graph"]
        primary = self.item_by_section.get(search["top3"][0]["section"]) if search["top3"] else None
        causes = [{"candidate": c["name"], "status": c.get("status") or "待检测确认",
                   "support": "知识图谱"} for c in facts.get("causes", [])]
        if not causes and primary:
            if primary.get("root_cause"):
                causes.append({"candidate": primary["root_cause"], "status": "待现场补充验证",
                               "support": "历史案例（不可直接认定为当前故障）"})
            for c in primary.get("root_cause_candidates", [])[:2]:
                causes.append({"candidate": c, "status": "待检测确认", "support": "专题知识"})
        if not causes:
            causes = [{"candidate": "故障根因未确认，需现场检测", "status": "待现场补充验证",
                       "support": "证据不足"}]
        spares = facts.get("spares") or []
        if not spares and primary:
            spares = [{"part_no": p, "name": "待ERP校验"} for p in primary.get("spares", [])]
        steps: List[Dict] = []
        source_steps = (primary or {}).get("inspection_steps") or []
        for s in source_steps[:6]:
            steps.append({"step_order": len(steps) + 2, "is_safety_warning": False,
                          "action": str(s)[:160], "requires_certificate": "高压电工证"})
        if not steps:
            steps = [{"step_order": 2, "is_safety_warning": False,
                      "action": "按知识库排查步骤逐项检测并记录实测值"}]
        fault_type = (rw.matched[0]["standard_term"] if rw.matched else
                      (facts.get("title") or (primary or {}).get("title") or "待确认故障"))
        return {"causes": causes, "candidates": causes, "spares_candidates": spares,
                "repair_steps": steps,
                "fault_type": fault_type, "primary_section": (primary or {}).get("section"),
                "system": (primary or {}).get("system") or "变频/驱动"}

    def _confidence(self, state: Dict, high_risk: bool) -> Dict:
        top = state["retrieval"]["top3"]
        # 规则精排分数是无界量纲，用饱和函数映射到 [0,1)，避免量纲变化导致置信度漂移
        top_raw = float(top[0].get("score") or 0.0) if top else 0.0
        top_score = top_raw / (top_raw + 0.6) if top_raw > 0 else 0.0
        entity_cov = min(1.0, len(state["candidates"]) / 3.0)
        fault_code = (state.get("fault_code") or "").upper()
        top_codes = {str(c).upper() for c in ((top[0].get("fault_codes") or []) if top else [])}
        code_support = 1.0 if fault_code and fault_code in top_codes else 0.0
        retrieval = 0.55 * top_score + 0.25 * entity_cov + 0.20 * code_support
        facts = state["graph"]
        graph_score = 1.0 if facts.get("found") and facts.get("causes") and facts.get("measures") else (
            0.6 if facts.get("found") else 0.15)
        scada_score = self.confidence.scada_consistency(
            state["scada"]["points"]["points"], expected_overcurrent=state.get("fault_code", "").startswith("ERR"))
        ev_types = set()
        for e in state["evidence"]:
            ev_types.add("knowledge")
        if facts.get("found"):
            ev_types.add("graph")
        if state["scada"]["points"]["data_status"] in {"MOCK", "REAL"}:
            ev_types.add("scada")
        if state["safety"].get("passed"):
            ev_types.add("safety")
        evidence = len(ev_types) / 4.0
        penalties = []
        if state["scada"]["points"]["data_status"] == "MOCK":
            penalties.append(0.10)
        if state["injections"]:
            penalties.append(0.15)
        if not facts.get("found"):
            penalties.append(0.10)
        return self.confidence.score(retrieval, graph_score, scada_score, evidence, penalties)

    # ---------------- 结构化输出 ----------------
    def _assemble(self, state: Dict) -> Dict:
        """装配六要素 JSON（实现见 output.py）。"""
        return assemble_payload(state, self.doc_paths)

    # ---------------- 状态与恢复 ----------------
    def _tick(self, state: Dict, tool: bool = False) -> None:
        state["steps"] += 1
        if tool:
            state["tool_calls"] += 1
        if state["steps"] > CONFIG.MAX_STEPS or state["tool_calls"] > CONFIG.MAX_TOOL_CALLS:
            state["human_review"] = {"required": True, "status": "PENDING",
                                     "reason": "超过最大步数/工具调用次数，强制转人工"}
        self._save_state(state)

    def _save_state(self, state: Dict) -> None:
        path = self.session_dir / f"{state['session_id']}.json"
        json_write(path, state)

    def resume(self, session_id: str) -> Dict:
        """从检查点恢复（演示会话中断后的状态恢复）。"""
        path = self.session_dir / f"{session_id}.json"
        if not path.exists():
            return {"resumed": False, "reason": "检查点不存在"}
        state = json.loads(path.read_text(encoding="utf-8"))
        return {"resumed": True, "session_id": session_id, "node": state.get("node"),
                "steps": state.get("steps"), "result": state.get("result")}
