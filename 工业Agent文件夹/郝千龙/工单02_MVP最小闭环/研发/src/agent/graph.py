# -*- coding: utf-8 -*-
"""LangGraph 工业故障诊断 Agent 编排。

工作流：
normalize → retrieve → scada_query → graph_query → fuse → reason
→ safety_check → evaluate_confidence → (output | human_review)

状态通过 LangGraph Checkpointer（thread_id=session_id）保持，支持多轮会话；
低置信度/安全不通过时进入显式人工审核节点，状态可持久化后恢复。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from src.agent.confidence import ConfidenceEvaluator
from src.agent.nodes import DiagnosticNodes
from src.agent.safety import SafetyGate
from src.agent.state import DiagState, new_state
from src.core.config import get_settings
from src.observability.trace import TraceRecorder
from src.retrieval.graph import KnowledgeGraph
from src.retrieval.hybrid import HybridRetriever
from src.tools.erp import ErpClient
from src.tools.scada import ScadaClient


class DiagnosticAgent:
    """诊断 Agent 门面：构建图、执行、持久化。"""

    def __init__(self, config_path: str | None = None, scheme: str = "anchor",
                 enable_rerank: bool = True) -> None:
        self.settings = get_settings(config_path)
        self.paths = self.settings.paths
        self.scheme = scheme
        self.retriever = HybridRetriever(scheme=scheme, config_path=config_path,
                                         enable_rerank=enable_rerank)
        self.scada = ScadaClient(self.settings.section("scada"))
        self.erp = ErpClient(self.settings.section("erp"))
        self.safety = SafetyGate()
        self.confidence = ConfidenceEvaluator(
            threshold=float(self.settings.get("agent.confidence_threshold", 0.75)))
        self.kg = self._load_or_build_graph()
        self.trace = TraceRecorder(self.settings.get("observability.trace_file"))
        self.nodes = DiagnosticNodes(
            self.retriever, self.scada, self.kg, self.safety, self.confidence,
            erp=self.erp, max_steps=int(self.settings.get("agent.max_steps", 20)))
        self.checkpointer = MemorySaver()
        self.app = self._build_graph()
        self.checkpoint_dir = self.paths["storage_dir"] / "checkpoints"
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    def _load_or_build_graph(self) -> KnowledgeGraph:
        """优先加载已构建图谱；缺失时从锚点切块实时抽取。"""
        path = self.paths["storage_dir"] / "graph.json"
        kg = KnowledgeGraph()
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            kg.nodes = {n["id"]: n for n in data.get("nodes", [])}
            kg.edges = data.get("edges", [])
            kg._edge_keys = {(e["source"], e["relation"], e["target"]) for e in kg.edges}
            if kg.nodes:
                return kg
        from src.knowledge.vector_store import VectorStore
        store = VectorStore(self.paths["index_dir"] / "anchor",
                            dim=self.settings.get("embedding.dim", 768))
        kg.build_from_chunks(store.all_chunks())
        kg.save(path)
        kg.save_cypher(self.paths["storage_dir"] / "graph.cypher")
        return kg

    # ------------------------------------------------------------------
    def _traced(self, name: str, func):
        """节点包装：统一 Trace 埋点与异常兜底。"""
        async def wrapper(state: DiagState) -> Dict[str, Any]:
            trace_id = state.get("trace_id", "unknown")
            with self.trace.span(trace_id, name, node=name,
                                 steps=state.get("steps", 0)) as span:
                result = func(state)
                if hasattr(result, "__await__"):
                    result = await result
                span.attributes.update({
                    "steps_after": result.get("steps", state.get("steps", 0)),
                    "tool_calls": result.get("tool_calls", state.get("tool_calls", 0)),
                })
                return result
        return wrapper

    def _build_graph(self):
        sg = StateGraph(DiagState)
        sg.add_node("normalize", self._traced("normalize", self.nodes.normalize))
        sg.add_node("retrieve", self._traced("retrieve", self.nodes.retrieve))
        sg.add_node("scada_query", self._traced("scada_query", self.nodes.scada_query))
        sg.add_node("graph_query", self._traced("graph_query", self.nodes.graph_query))
        sg.add_node("fuse", self._traced("fuse", self.nodes.fuse))
        sg.add_node("reason", self._traced("reason", self.nodes.reason))
        sg.add_node("spare_query", self._traced("spare_query", self.nodes.spare_query))
        sg.add_node("safety_check", self._traced("safety_check", self.nodes.safety_check))
        sg.add_node("confidence", self._traced("confidence", self.nodes.evaluate_confidence))
        sg.add_node("human_review", self._traced("human_review", self.nodes.human_review))
        sg.add_node("output", self._traced("output", self.nodes.output))

        sg.set_entry_point("normalize")
        sg.add_edge("normalize", "retrieve")
        sg.add_edge("retrieve", "scada_query")
        sg.add_edge("scada_query", "graph_query")
        sg.add_edge("graph_query", "fuse")
        sg.add_edge("fuse", "reason")
        sg.add_edge("reason", "spare_query")
        sg.add_edge("spare_query", "safety_check")
        sg.add_edge("safety_check", "confidence")
        sg.add_conditional_edges(
            "confidence",
            lambda s: "human_review" if s.get("need_human_review") else "output",
            {"human_review": "human_review", "output": "output"},
        )
        sg.add_edge("human_review", END)
        sg.add_edge("output", END)
        return sg.compile(checkpointer=self.checkpointer)

    # ------------------------------------------------------------------
    async def run(self, query: str, session_id: str = "default",
                  device_id: str = "EQ-PORT-CRANE-03", site_id: str = "East_China",
                  user_role: str = "technician") -> Dict[str, Any]:
        """执行一次完整诊断，返回六要素结果 + Trace 摘要。"""
        trace_id = self.trace.new_trace()
        state = new_state(session_id, trace_id, query, device_id, site_id, user_role)
        config = {"configurable": {"thread_id": session_id}, "recursion_limit": 40}
        t0 = time.perf_counter()
        result = await self.app.ainvoke(state, config)
        # 步数/工具调用超限保护（防御性兜底）
        max_steps = int(self.settings.get("agent.max_steps", 20))
        max_tools = int(self.settings.get("agent.max_tool_calls", 15))
        if result.get("steps", 0) > max_steps or result.get("tool_calls", 0) > max_tools:
            result["need_human_review"] = True
            result["review_reason"] = "超过最大执行步数/工具调用次数，强制转人工"
        # 是否为人工审核分支：审核分支也需产出结构化结果供前端展示
        if not result.get("output"):
            result["output"] = self.nodes.output(result)["output"]
        spans = self.trace.flush(trace_id)
        result["trace"] = self.trace.summary(trace_id)
        result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        result["trace"]["node_count"] = len(spans)
        if result.get("need_human_review"):
            self._save_checkpoint(trace_id, result)
        return result

    # ------------------------------------------------------------------
    def _save_checkpoint(self, trace_id: str, state: Dict[str, Any]) -> None:
        """人工审核前的状态快照，支持会话中断后恢复。"""
        payload = {k: v for k, v in state.items() if k not in ("trace",)}
        path = self.checkpoint_dir / f"{trace_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8")

    def load_checkpoint(self, trace_id: str) -> Dict[str, Any] | None:
        path = self.checkpoint_dir / f"{trace_id}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    def stats(self) -> Dict[str, Any]:
        return {
            "retriever": self.retriever.stats(),
            "graph": self.kg.stats(),
            "scada": self.scada.log_stats(),
            "nodes": ["normalize", "retrieve", "scada_query", "graph_query", "fuse",
                      "reason", "spare_query", "safety_check", "confidence",
                      "human_review", "output"],
            "max_steps": int(self.settings.get("agent.max_steps", 20)),
        }
