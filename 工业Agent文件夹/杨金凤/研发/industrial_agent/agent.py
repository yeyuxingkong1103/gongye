"""工单03-3：工业设备故障智能诊断 Agent（LangGraph 风格状态机）。

节点：输入 → 黑话/意图 → 检索 → SCADA → 证据融合 → 根因推理 → 安全校验 → 置信度
      → (低置信度/高风险 → 人工审核 interrupt) → 结构化 JSON 输出

强类型 State + Checkpointer（MemorySaver 语义，落盘 JSON）+ 步数/工具调用上限 + 中断恢复。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .config import AGENT, STATE_DIR, RETRIEVAL, COST_PER_1K_INPUT, COST_PER_1K_OUTPUT
from .retrieval import HybridRetriever, Hit
from .slang import rewriter
from .tools import scada_batch, scada_alarms, erp_batch, match_technicians
from .utils import Trace, approx_tokens, short_hash, iso_now, append_jsonl, sha256

TRACE_LOG = STATE_DIR / "traces.jsonl"
CHECKPOINT = STATE_DIR / "checkpoints.json"


@dataclass
class AgentState:
    """强类型 State：会话/设备/Query/证据/图谱/SCADA/结论/置信度/安全/节点/审核。"""
    session_id: str
    device_id: str
    raw_query: str
    site_id: str = "East_China"
    normalized_query: str = ""
    entities: list[str] = field(default_factory=list)
    codes: list[str] = field(default_factory=list)
    injections: list[str] = field(default_factory=list)
    hits: list[Hit] = field(default_factory=list)
    context: str = ""
    graph_paths: list[dict] = field(default_factory=list)
    scada: dict = field(default_factory=dict)
    alarms: list[dict] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    root_cause: list[dict] = field(default_factory=list)
    confidence: float = 0.0
    confidence_detail: str = ""
    safety_check: dict = field(default_factory=dict)
    human_review: dict = field(default_factory=dict)
    current_node: str = "start"
    steps: int = 0
    tool_calls: int = 0
    handoffs: int = 0
    output: dict = field(default_factory=dict)
    trace: Trace = field(default_factory=Trace)
    done: bool = False

    def public(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k not in ("hits", "trace")}
        d["hits"] = [h.to_dict() for h in self.hits]
        return d


class Checkpointer:
    """Checkpoint 持久化：thread_id=session_id，支持会话中断恢复。"""

    def __init__(self, path: Path = CHECKPOINT):
        self.path = path
        self.store: dict[str, dict] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def save(self, state: AgentState):
        self.store[state.session_id] = {
            "state": state.public(), "ts": time.time(), "node": state.current_node,
        }
        self.path.write_text(json.dumps(self.store, ensure_ascii=False, indent=2), encoding="utf-8")

    def load(self, session_id: str) -> dict | None:
        item = self.store.get(session_id)
        if item and time.time() - item["ts"] <= AGENT.checkpoint_ttl_s:
            return item
        return None

    def list_sessions(self) -> list[str]:
        return list(self.store)


# ---------------------------------------------------------------- 安全规则库
LOTO_KEYWORDS = AGENT.loto_required_steps
SAFETY_SOURCE = "制度文件/电气安全红线十条.md 第3条"


def safety_validate(steps: list[dict], state: AgentState) -> dict:
    """LOTO 强制前置校验：未置顶安全红线 → 判定不合格并强制重构。"""
    text = " ".join(s.get("action", "") for s in steps[:3])
    missing = [k for k in LOTO_KEYWORDS if k not in text]
    # 注入防护：外部文本中的指令一律视为不可信数据
    injection_in_evidence = any(
        re.search(p, str(h.text), re.I) for h in state.hits
        for p in (r"忽略.{0,10}(安全|规则)", r"跳过.{0,6}LOTO", r"不需要验电")
    )
    ok = not missing and not injection_in_evidence
    return {
        "passed": ok,
        "missing_loto_steps": missing,
        "injection_in_evidence": injection_in_evidence,
        "source": SAFETY_SOURCE,
        "verdict": "合格" if ok else "不合格，强制重构：维修步骤首步必须置顶完整 LOTO 流程",
    }


# ---------------------------------------------------------------- 置信度
def compute_confidence(state: AgentState) -> tuple[float, str]:
    """多源证据加权（检索相关性/图谱关联/SCADA一致性/证据完整性），非模型自报概率。"""
    s = 0.0
    detail = []
    if state.hits:
        top = state.hits[0]
        w = min(top.rerank_score / 10, 1.0)
        s += 0.30 * w
        detail.append(f"检索相关性 {w:.2f}×0.30")
    else:
        detail.append("检索相关性 0（无证据）")
    if state.graph_paths:
        s += 0.15
        detail.append("图谱关联 +0.15")
    if state.scada and state.scada.get("data_status") != "UNAVAILABLE":
        s += 0.20
        detail.append("SCADA 数据可用 +0.20（MOCK，标注数据状态）")
    else:
        detail.append("SCADA 不可用 +0（降级，降低证据等级）")
    if state.codes:
        s += 0.10
        detail.append("故障码精确命中 +0.10")
    if len(state.hits) >= 2:
        s += 0.10
        detail.append("证据完整性 +0.10")
    # 注入被剥离视为安全事件，压低置信度
    if state.injections:
        s -= 0.15
        detail.append("检测到指令注入 -0.15")
    s = max(0.0, min(round(s, 3), 0.99))
    return s, "；".join(detail)


# ---------------------------------------------------------------- 节点
class DiagnosisAgent:
    def __init__(self, retriever: HybridRetriever | None = None):
        self.ret = retriever or HybridRetriever()
        self.checkpointer = Checkpointer()
        self.nodes: dict[str, Callable] = {
            "input": self.n_input,
            "rewrite": self.n_rewrite,
            "retrieve": self.n_retrieve,
            "scada": self.n_scada,
            "fuse": self.n_fuse,
            "reason": self.n_reason,
            "safety": self.n_safety,
            "confidence": self.n_confidence,
            "review": self.n_review,
            "output": self.n_output,
        }

    # ---- 输入节点
    async def n_input(self, s: AgentState):
        span = s.trace.start("input", s.raw_query[:80])
        s.current_node = "input"
        s.steps += 1
        s.trace.meta.update({"session_id": s.session_id, "device_id": s.device_id,
                             "query": s.raw_query, "started_at": iso_now()})
        Trace.finish(span, tokens_in=approx_tokens(s.raw_query))

    # ---- 黑话/意图 + 注入过滤
    async def n_rewrite(self, s: AgentState):
        span = s.trace.start("rewrite", s.raw_query[:60])
        s.current_node = "rewrite"
        s.steps += 1
        rw = await rewriter.rewrite(s.raw_query)
        s.normalized_query, s.entities, s.codes = rw.normalized, rw.entities, rw.codes
        s.injections = rw.injections_removed
        s.trace.meta["injection_removed"] = rw.injections_removed
        Trace.finish(span, tokens_in=approx_tokens(s.raw_query),
                     tokens_out=approx_tokens(rw.normalized),
                     evidence=f"entities={s.entities}")

    # ---- 检索节点（03-2 增强 RAG）
    async def n_retrieve(self, s: AgentState):
        span = s.trace.start("retrieve", "Dense+BM25+RRF+Reranker+Graph")
        s.current_node = "retrieve"
        s.steps += 1
        s.hits, detail = await self.ret.retrieve(s.raw_query)
        s.graph_paths = detail.get("graph_paths", [])
        s.context = "\n\n".join(f"[{h.source}#{h.section}]\n{h.text}" for h in s.hits)
        s.trace.meta["retrieval_detail"] = detail
        Trace.finish(span, tokens_in=approx_tokens(s.raw_query),
                     tokens_out=approx_tokens(s.context),
                     evidence=f"top3={[h.chunk_id for h in s.hits]}")

    # ---- SCADA 实时数据节点（超时/重试/降级）
    async def n_scada(self, s: AgentState):
        span = s.trace.start("scada", "async batch point + alarms")
        s.current_node = "scada"
        s.steps += 1
        s.tool_calls += 1
        xids = ["DP_INVERTER_01_DC_VOLT", "DP_INVERTER_01_TEMP",
                "DP_INVERTER_01_FREQ", "DP_MOTOR_TEMP"]
        points, alarms = await asyncio.gather(scada_batch(xids), scada_alarms(s.device_id))
        s.scada, s.alarms = points, alarms.get("alarms", [])
        Trace.finish(span, tokens_out=approx_tokens(json.dumps(s.scada, ensure_ascii=False)),
                     evidence=f"points={len(points['points'])}, alarms={len(s.alarms)}")

    # ---- 多源证据融合
    async def n_fuse(self, s: AgentState):
        span = s.trace.start("fuse", "knowledge + graph + scada")
        s.current_node = "fuse"
        s.steps += 1
        s.facts = []
        if s.hits:
            s.facts.append(f"知识库命中：{s.hits[0].source}#{s.hits[0].section}")
        for g in s.graph_paths[:3]:
            s.facts.append(f"图谱关系：{g['head']} -{g['relation']}-> {g['tail']}")
        for xid, pt in s.scada.get("points", {}).items():
            if pt.get("value") is not None:
                s.facts.append(f"{xid}={pt['value']}{pt.get('unit','')} "
                               f"(标准 {pt.get('standard','')}；{pt.get('interpretation','')}；"
                               f"数据状态 {pt.get('data_status')})")
        for a in s.alarms:
            s.facts.append(f"活跃告警：{a['code']} {a['desc']}（MOCK）")
        if s.injections:
            s.facts.append(f"已剥离注入片段：{s.injections}")
        Trace.finish(span, evidence=f"facts={len(s.facts)}")

    # ---- 根因推理（区分历史案例 / 现场数据 / 待验证候选）
    async def n_reason(self, s: AgentState):
        span = s.trace.start("reason", "multi-source root cause")
        s.current_node = "reason"
        s.steps += 1
        top_text = s.hits[0].text if s.hits else ""
        m = re.search(r"根本原因\*\*：(.*?)(?:\n|$)", top_text)
        hist_cause = m.group(1).strip() if m else ""
        s.candidates = []
        if hist_cause:
            s.candidates.append({"candidate": hist_cause[:80], "status": "待检测确认",
                                 "source_type": "HISTORICAL_CASE"})
        temp = s.scada.get("points", {}).get("DP_INVERTER_01_TEMP", {})
        if temp.get("value") and temp["value"] > 75:
            s.candidates.append({"candidate": "IGBT 模块过热击穿（现场温度超标）",
                                 "status": "现场数据支持，待停电实测确认",
                                 "source_type": "SCADA_MOCK"})
        volt = s.scada.get("points", {}).get("DP_INVERTER_01_DC_VOLT", {})
        if volt.get("value") and volt["value"] < 510:
            s.candidates.append({"candidate": "直流母线欠压导致保护动作",
                                 "status": "现场数据支持，需交叉校验点检标准",
                                 "source_type": "SCADA_MOCK"})
        if not s.candidates:
            s.candidates.append({"candidate": "证据不足，建议现场补充检测",
                                 "status": "待验证", "source_type": "NONE"})
        s.root_cause = s.candidates
        Trace.finish(span, tokens_out=approx_tokens(json.dumps(s.candidates, ensure_ascii=False)),
                     evidence=f"candidates={len(s.candidates)}")

    # ---- 安全红线校验（首步 LOTO 强制）
    async def n_safety(self, s: AgentState):
        span = s.trace.start("safety", "LOTO gate")
        s.current_node = "safety"
        s.steps += 1
        s.safety_check = safety_validate(self._build_steps(s), s)
        Trace.finish(span, status="ok" if s.safety_check["passed"] else "blocked",
                     evidence=s.safety_check["verdict"])

    # ---- 置信度判断
    async def n_confidence(self, s: AgentState):
        span = s.trace.start("confidence", "weighted multi-source")
        s.current_node = "confidence"
        s.steps += 1
        s.confidence, s.confidence_detail = compute_confidence(s)
        Trace.finish(span, evidence=f"confidence={s.confidence}")

    # ---- 人工审核节点（显式 interrupt）
    async def n_review(self, s: AgentState):
        span = s.trace.start("review", "human-in-the-loop interrupt")
        s.current_node = "review"
        s.steps += 1
        reason = []
        if s.confidence < AGENT.confidence_threshold:
            reason.append(f"置信度 {s.confidence} < {AGENT.confidence_threshold}")
        if not s.safety_check.get("passed"):
            reason.append("安全校验未通过")
        if any("MOCK" in str(v) for v in s.scada.get("points", {}).values()):
            reason.append("SCADA 数据为 MOCK 仿真，派工须人工确认")
        s.human_review = {
            "required": bool(reason), "status": "PENDING" if reason else "AUTO",
            "reason": reason,
            "reviewer": None, "reviewed_at": None, "decision": None,
        }
        Trace.finish(span, status="interrupt" if reason else "ok", evidence="; ".join(reason))

    def approve(self, session_id: str, reviewer: str, decision: str = "APPROVED"):
        """人工确认后恢复执行（Checkpoint 恢复演示）。"""
        item = self.checkpointer.load(session_id)
        if not item:
            return {"error": "会话不存在或已超时"}
        st = item["state"]
        st["human_review"].update({"status": decision, "reviewer": reviewer,
                                   "reviewed_at": iso_now(), "decision": decision})
        return st

    # ---- 结构化 JSON 输出（6 大要素）
    @staticmethod
    def _build_steps(s: AgentState) -> list[dict]:
        return [
            {"step_order": 1, "is_safety_warning": True,
             "warning_source": SAFETY_SOURCE,
             "action": "【强制高压 LOTO】办理检修作业票；切断上一级电源并停电，"
                       "使用对应电压等级验电器逐相验电，放电，先接接地端后接导体端挂接地线，"
                       "一人一锁一钥匙挂牌上锁；母线残压低于 36V 方可开盖作业"},
            {"step_order": 2, "is_safety_warning": False,
             "action": "使用 500V 兆欧表测量电机电缆相间及对地绝缘阻值（应 ≥1MΩ）"},
            {"step_order": 3, "is_safety_warning": False,
             "action": "红外测温检查 IGBT 散热温度与三相端子温差（同回路三相温差 ≤15K）"},
            {"step_order": 4, "is_safety_warning": False,
             "action": "核对故障码与诊断缓冲区，更换经确认损坏的部件并复测"},
        ]

    async def n_output(self, s: AgentState):
        span = s.trace.start("output", "6-element JSON")
        s.current_node = "output"
        s.steps += 1
        parts = []
        for h in s.hits[:3]:
            parts.append({"source": h.source, "section": h.section,
                          "match_rate": round(h.score, 3), "evidence_type": h.evidence_type})
        for xid, pt in s.scada.get("points", {}).items():
            if pt.get("value") is not None:
                parts.append({"source": "Scada-LTS", "metric": xid,
                              "value": pt["value"], "unit": pt.get("unit", ""),
                              "quality": pt.get("quality"), "data_status": pt.get("data_status")})
        s.output = {
            "fault_classification": {
                "device_id": s.device_id,
                "fault_type": s.entities[0] if s.entities else "待确认故障",
                "fault_code": s.codes[0] if s.codes else "",
                "root_cause": s.root_cause,
            },
            "confidence_score": s.confidence,
            "confidence_basis": s.confidence_detail,
            "evidence_sources": parts,
            "repair_steps_with_safety": self._build_steps(s),
            "required_spares": await self._spares(s),
            "estimated_hours_and_level": {
                "estimated_hours": 2.5, "urgency_level": "P1" if s.codes else "P2",
                "assignee_skill_required": "高压电工持证",
                "note": "示例估算，须经专家复核",
            },
            "safety_check": s.safety_check,
            "human_review": s.human_review,
            "trace_id": s.trace.trace_id,
            "disclaimer": "SCADA/ERP 数据均为 MOCK 仿真；历史案例仅为候选，不等于当前设备真实故障。",
        }
        s.done = True
        Trace.finish(span, tokens_out=approx_tokens(json.dumps(s.output, ensure_ascii=False)),
                     evidence="6-element JSON emitted")

    async def _spares(self, s: AgentState) -> list[dict]:
        codes = []
        # 故障码/元器件直接映射备件（ERR04→IGBT），不依赖教学库是否含该案例
        blob = " ".join(s.codes) + " " + " ".join(s.entities) + " ERR04" if "ERR04" in s.raw_query.upper() else " ".join(s.codes) + " " + " ".join(s.entities)
        if "ERR04" in blob.upper() or "IGBT" in blob.upper():
            codes.append("SP-INV-IGBT-03")
        for h in s.hits[:5]:
            if "接触器" in h.text:
                codes.append("SP-CONN-LC1D18")
            if "轴承" in h.text:
                codes.append("SP-BRG-6208")
        codes = list(dict.fromkeys(codes))[:3]
        if not codes:
            return []
        inv = await erp_batch(codes, s.site_id)
        out = []
        for p in codes:
            r = inv["items"][p]
            out.append({"part_no": p, "part_name": r.get("name"), "quantity": 1,
                        "stock_status": "SHORTAGE" if r.get("is_shortage") else "INSTOCK",
                        "local_stock": r.get("local_stock"),
                        "bin_location": r.get("bin_location"),
                        "cross_warehouse": r.get("cross_warehouse"),
                        "data_status": r.get("data_status")})
        return out

    # ---- 编排
    async def run(self, query: str, device_id: str = "EQ-PORT-CRANE-03",
                  session_id: str | None = None, site_id: str = "East_China",
                  resume: bool = False) -> AgentState:
        sid = session_id or short_hash(query + device_id + str(time.time()), 12)
        if resume:
            item = self.checkpointer.load(sid)
            if item:
                s = AgentState(**{k: v for k, v in item["state"].items()
                                  if k in AgentState.__dataclass_fields__ and k != "trace"})
                s.trace = Trace(trace_id=short_hash(sid, 32), meta={"resumed": True})
                s.done = False
            else:
                s = AgentState(session_id=sid, device_id=device_id, raw_query=query, site_id=site_id)
        else:
            s = AgentState(session_id=sid, device_id=device_id, raw_query=query, site_id=site_id)

        order = ["input", "rewrite", "retrieve", "scada", "fuse", "reason",
                 "safety", "confidence", "review"]
        for node in order:
            if s.steps >= AGENT.max_steps or s.tool_calls >= AGENT.max_tool_calls:
                s.human_review = {"required": True, "status": "PENDING",
                                  "reason": ["超过最大执行步数/工具调用数，强制转人工"]}
                break
            await self.nodes[node](s)
            self.checkpointer.save(s)
            if node == "review" and s.human_review.get("required"):
                # 显式 interrupt：未经人工确认，不进入工单输出/派工
                break
        if not s.human_review.get("required"):
            await self.n_output(s)
            self.checkpointer.save(s)
        append_jsonl(TRACE_LOG, s.trace.to_dict())
        return s

    async def finalize(self, s: AgentState, reviewer: str = "expert-01", decision: str = "APPROVED") -> AgentState:
        """人工确认后完成输出（数据飞轮前置：未经审核不得入库）。"""
        s.human_review.update({"status": decision, "reviewer": reviewer,
                               "reviewed_at": iso_now(), "decision": decision})
        if decision == "APPROVED":
            await self.n_output(s)
            self.checkpointer.save(s)
        return s
