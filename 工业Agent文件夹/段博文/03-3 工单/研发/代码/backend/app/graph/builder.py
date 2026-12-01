"""
工单03-3 LangGraph 工作流装配。

工作流（与工单建议一致）：
用户故障报修 → 故障意图识别与实体提取 → 工业增强 RAG 检索 → Neo4j 图谱查询 →
SCADA 实时数据查询 → 多源证据融合 → 故障根因推理 → 置信度评估 → 安全红线校验 →
（合规且置信度达标？）是 → 结构化 JSON 输出；否 → 人工专家审核 → 输出。

条件分支：
1. 闲聊/信息不足 → 直接返回补充信息提示，不进入诊断；
2. 低置信度、安全拦截、高风险作业 → 人工审核节点（LangGraph interrupt）；
3. 超过最大步数（≤20）→ 强制转人工，防止无限循环。
"""
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from app import config
from app.graph.nodes_input import (chitchat_node, graph_node, input_node, retrieve_node, scada_node)
from app.graph.nodes_output import output_node, review_node, safety_node
from app.graph.nodes_reason import confidence_node, fuse_node, reason_node
from app.graph.state import AgentState, initial_state
from app.services.tracing import get_registry


def route_after_input(state: dict) -> str:
    """入口分支：诊断意图走完整链路，其他意图直接结束。"""
    if state.get("intent") == "chat" or not state.get("device_id"):
        return "chitchat"
    return "retrieve"


def route_after_safety(state: dict) -> str:
    """安全之后的分支：需要审核则中断，否则直接输出。"""
    if state.get("step_count", 0) > config.MAX_STEPS:
        return "review"
    confidence = state.get("confidence", {})
    safety = state.get("safety", {})
    need_review = (confidence.get("requires_review", False)
                   or safety.get("blocked", False)
                   or safety.get("requires_approval", False))
    return "review" if need_review else "output"


def build_graph():
    """装配并编译单体诊断 Agent。"""
    builder = StateGraph(AgentState)
    builder.add_node("input", input_node)
    builder.add_node("chitchat", chitchat_node)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("graph_query", graph_node)
    builder.add_node("scada_query", scada_node)
    builder.add_node("fuse", fuse_node)
    builder.add_node("reason", reason_node)
    builder.add_node("confidence", confidence_node)
    builder.add_node("safety", safety_node)
    builder.add_node("review", review_node)
    builder.add_node("output", output_node)

    builder.set_entry_point("input")
    builder.add_conditional_edges("input", route_after_input, {"chitchat": "chitchat", "retrieve": "retrieve"})
    builder.add_edge("chitchat", END)
    builder.add_edge("retrieve", "graph_query")
    builder.add_edge("graph_query", "scada_query")
    builder.add_edge("scada_query", "fuse")
    builder.add_edge("fuse", "reason")
    builder.add_edge("reason", "confidence")
    builder.add_edge("confidence", "safety")
    builder.add_conditional_edges("safety", route_after_safety, {"review": "review", "output": "output"})
    builder.add_edge("review", "output")
    builder.add_edge("output", END)

    # MemorySaver：开发态内存检查点；生产可替换为 RedisSaver / 数据库持久化
    return builder.compile(checkpointer=MemorySaver())


DIAGNOSIS_GRAPH = build_graph()


def run_diagnosis(query: str, device_id: str = None, session_id: str = None,
                  mode: str = "single", scada_mode: str = "normal",
                  auto_review: bool = True) -> dict:
    """执行一次诊断；返回最终 State 与追踪信息。"""
    session_id = session_id or "sess-" + uuid.uuid4().hex[:10]
    collector = get_registry().create(session_id)  # 每次诊断独立 Trace
    state = initial_state(session_id, query, collector.trace_id, device_id, mode, scada_mode, auto_review)
    configurable = {"configurable": {"thread_id": session_id}}
    result = DIAGNOSIS_GRAPH.invoke(state, config=configurable)
    interrupted = bool(result.get("__interrupt__"))
    if not interrupted:
        collector.finish(result.get("status", "OK"))
    return {
        "session_id": session_id,
        "trace_id": collector.trace_id,
        "interrupted": interrupted,
        "interrupt_payload": result.get("__interrupt__", None),
        "state": result,
    }


def get_session_state(session_id: str) -> dict:
    """读取会话最新检查点（用于中断恢复与状态查询）。"""
    snapshot = DIAGNOSIS_GRAPH.get_state({"configurable": {"thread_id": session_id}})
    return dict(snapshot.values) if snapshot else {}
