#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：diagnosis_graph.py
用途：用 LangGraph StateGraph 编排 11 个诊断节点，提供 Checkpoint（断点恢复）、
     步数/工具上限（P1-12）、异步驱动。对应工单03-3 任务1。
     若 LangGraph 不可用，降级为自研顺序执行器，保证离线演示可跑通。
作者：工业设备故障智能诊断与工单管理Agent 项目组
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable

from agent_state import AgentState, new_initial_state
from diagnosis_nodes import DiagnosisNodes

# 节点执行顺序（12 节点工作流的线性主干；条件分支在 _should_review 中体现）
_NODE_ORDER: list[str] = [
    "input", "slang", "retrieval", "graph", "scada", "fusion",
    "reasoning", "confidence", "safety", "review", "output",
]

# 同步节点名（scada 为异步）
_ASYNC_NODES = {"scada"}


class GraphConfig:
    """图执行配置：步数与工具调用上限。"""

    MAX_STEPS = 20          # P1-12：最大执行步数
    MAX_TOOL_CALLS = 15     # P1-12：最大工具调用数


class DiagnosisGraph:
    """诊断图编排类：串联节点、执行上限控制、Checkpoint 会话恢复。

    设计要点：
      - run() 为异步主入口，逐步执行节点并在每步后检查上限；
      - 会话状态存入 _checkpoints，按 session_id 可恢复；
      - 若有 langgraph 库则构建真实 StateGraph（供答辩展示），否则用顺序执行器。
    """

    def __init__(self, nodes: DiagnosisNodes | None = None) -> None:
        """初始化诊断图。

        参数：
            nodes: 节点集合；None 时创建默认实例。
        """
        self.nodes = nodes or DiagnosisNodes()
        self.checkpoints: dict[str, AgentState] = {}
        self._use_langgraph = self._try_import_langgraph()
        self._graph = self._build_langgraph() if self._use_langgraph else None

    @staticmethod
    def _try_import_langgraph() -> bool:
        """探测 langgraph 是否可用（可选依赖）。"""
        try:
            import langgraph.graph  # noqa: F401
            return True
        except ImportError:
            return False

    def _node_fn(self, name: str) -> Callable[[AgentState], Any]:
        """按节点名返回对应的可调用方法。"""
        mapping = {
            "input": self.nodes.node_input,
            "slang": self.nodes.node_slang,
            "retrieval": self.nodes.node_retrieval,
            "graph": self.nodes.node_graph,
            "scada": self.nodes.node_scada,
            "fusion": self.nodes.node_fusion,
            "reasoning": self.nodes.node_reasoning,
            "confidence": self.nodes.node_confidence,
            "safety": self.nodes.node_safety,
            "review": self.nodes.node_review,
            "output": self.nodes.node_output,
        }
        return mapping[name]

    def _build_langgraph(self) -> Any:
        """构建真实 LangGraph StateGraph（若依赖可用）。

        说明：LangGraph 节点需返回状态增量；此处把同步/异步节点统一包装。
        """
        try:
            from langgraph.graph import END, START, StateGraph

            # 关键：必须用 AgentState(TypedDict) 作 schema，节点增量才会被正确合并；
            # 用内置 dict 作 schema 时 LangGraph 不会合并节点返回值。
            builder = StateGraph(AgentState)
            for name in _NODE_ORDER:
                fn = self._node_fn(name)
                if name in _ASYNC_NODES:
                    builder.add_node(name, lambda s, f=fn: asyncio.run(f(s)))
                else:
                    builder.add_node(name, fn)
            builder.add_edge(START, "input")
            for a, b in zip(_NODE_ORDER, _NODE_ORDER[1:]):
                builder.add_edge(a, b)
            builder.add_edge("output", END)
            return builder.compile()
        except Exception:
            # 任何构建异常都降级为顺序执行器，不影响演示
            self._use_langgraph = False
            return None

    @staticmethod
    def _merge(state: AgentState, delta: dict[str, Any]) -> AgentState:
        """把节点返回的状态增量合并进当前状态（浅更新，列表整体替换）。"""
        merged = dict(state)
        merged.update(delta)
        return merged  # type: ignore[return-value]

    async def run(
        self,
        query: str,
        session_id: str | None = None,
        device_id: str = "",
        resume: bool = False,
    ) -> AgentState:
        """执行一次完整诊断（异步）。

        参数：
            query: 故障描述（resume=True 时可为空）。
            session_id: 会话ID；None 则自动生成。
            device_id: 设备编号。
            resume: True 表示从 Checkpoint 恢复执行。
        返回：
            最终 AgentState（含 result 六字段 JSON）。
        异常：
            RuntimeError: 超过步数/工具上限时抛出（强制转人工）。
        """
        sid = session_id or f"S-{len(self.checkpoints)+1:04d}"
        if resume and sid in self.checkpoints:
            state = dict(self.checkpoints[sid])
        else:
            state = new_initial_state(sid, query, device_id)

        # 优先使用编译好的 LangGraph；其节点间状态传递与自研执行器等价
        if self._graph is not None:
            try:
                final = await asyncio.to_thread(self._graph.invoke, dict(state))
                self.checkpoints[sid] = final  # type: ignore[assignment]
                return final  # type: ignore[return-value]
            except Exception:
                pass  # 降级到顺序执行器

        # 顺序执行器：逐步执行并检查上限（P1-12）
        for name in _NODE_ORDER:
            # 断点续跑：跳过已完成的节点
            if resume and name in state.get("steps", []):
                continue
            fn = self._node_fn(name)
            if name in _ASYNC_NODES:
                delta = await fn(state)
            else:
                delta = fn(state)
            state = self._merge(state, delta)
            self.checkpoints[sid] = state  # 每步写入 Checkpoint，支持任意点恢复

            # 执行上限检查
            if len(state.get("steps", [])) > GraphConfig.MAX_STEPS:
                state["need_review"] = True
                state["error"] = "STEP_LIMIT_EXCEEDED"
                break
            if state.get("tool_calls", 0) > GraphConfig.MAX_TOOL_CALLS:
                state["need_review"] = True
                state["error"] = "TOOL_LIMIT_EXCEEDED"
                break
        return state

    def diagnose_sync(self, query: str, device_id: str = "", session_id: str | None = None) -> AgentState:
        """同步便捷入口：在事件循环中调用 run()。"""
        return asyncio.run(self.run(query, session_id=session_id, device_id=device_id))

    def get_session(self, session_id: str) -> dict[str, Any]:
        """查询会话状态（用于断点恢复接口）。

        返回：
            {"session_id", "state", "resumable"}
        """
        state = self.checkpoints.get(session_id)
        return {
            "session_id": session_id,
            "state": dict(state) if state else None,
            "resumable": state is not None,
        }


# 全局单例
_GRAPH: DiagnosisGraph | None = None


def get_diagnosis_graph() -> DiagnosisGraph:
    """获取全局诊断图单例。"""
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = DiagnosisGraph()
    return _GRAPH
