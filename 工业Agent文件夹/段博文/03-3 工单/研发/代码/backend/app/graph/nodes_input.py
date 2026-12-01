"""
工单03-3 LangGraph 节点（一）：输入理解、知识检索、图谱查询、SCADA 采集。

每个节点都是纯函数式（读取 State → 返回增量字典），便于测试与可视化；
节点内部通过 node_span 写入统一 Trace（节点名、耗时、状态、Token、证据摘要）。
"""
from app import config
from app.data_loader import get_store
from app.nlu import get_nlu
from app.services.cache import count_tokens, get_governor
from app.services.compressor import get_compressor
from app.services.memory import get_memory
from app.services.safety import get_safety_guard
from app.services.tracing import node_span
from app.tools.kg import get_kg
from app.tools.rag import search_knowledge
from app.tools.scada import get_scada


def _bump(state: dict, node: str, extra: dict) -> dict:
    """统一推进步数并记录当前节点，避免每个节点重复写样板代码。"""
    extra.update({"current_node": node, "step_count": state.get("step_count", 0) + 1})
    return extra


def input_node(state: dict) -> dict:
    """故障输入节点：黑话归一化、实体抽取、意图识别、注入检测。"""
    with node_span(state["trace_id"], "input_understanding") as span:
        nlu = get_nlu()
        parsed = nlu.parse(state["raw_query"])
        device_id = state.get("device_id") or parsed["device_id"]
        device = get_store().get_device(device_id)
        injection = get_safety_guard().detect_injection(state["raw_query"])
        if device_id and state.get("device_id"):
            # 前端显式选择设备时，故障码抽取需按该设备类型补全前缀
            parsed["device_id"] = device_id
            parsed["fault_code"] = nlu.extract_fault_code(
                (device_id + " " if device_id.startswith("EJ2") else "") + state["raw_query"]
            )
        span["evidence_digest"] = f"device={device_id}, code={parsed['fault_code']}"
        span["tokens"] = count_tokens(state["raw_query"])
        result = {
            "normalized_query": parsed["normalized_query"],
            "intent": parsed["intent"],
            "device_id": device_id,
            "device_name": device.get("device_name", device_id),
            "site": device.get("site_name", ""),
            "component": device.get("component", ""),
            "fault_code": parsed["fault_code"],
            "fault_name": get_kg().fault_name(parsed["fault_code"]),
            "symptoms": parsed["symptoms"],
            "injection_hits": injection,
            "turn": state.get("turn", 1),
            "status": "RUNNING",
        }
        get_memory().short.put(state["session_id"], {"query": state["raw_query"], "device_id": device_id})
        return _bump(state, "input_understanding", result)


def chitchat_node(state: dict) -> dict:
    """闲聊/无效输入分支：不进入诊断链路，直接提示补充信息。"""
    with node_span(state["trace_id"], "chitchat") as span:
        span["evidence_digest"] = "non-diagnosis intent"
        return _bump(state, "chitchat", {
            "status": "NEED_MORE_INFO",
            "diagnosis": {
                "diagnosis_summary": "当前描述缺少设备与故障现象，请补充设备编号、故障码或报警表现后再诊断。",
                "confidence_score": 0.0,
                "review": {"status": "NEED_MORE_INFO"},
            },
        })


def retrieve_node(state: dict) -> dict:
    """知识检索节点：调用 03-2 混合检索（BM25 + 向量 + RRF + 重排）。"""
    with node_span(state["trace_id"], "knowledge_retrieval") as span:
        query = state.get("normalized_query") or state["raw_query"]
        fault_name = state.get("fault_name", "")
        hits = search_knowledge(query, k=3, fault_name=fault_name)
        compressed, stats = get_compressor().compress_hits(hits)
        memory_hits = get_memory().long.search(state.get("device_id", ""), query, top_k=2)

        # Prompt 前缀缓存：系统提示与 Few-shot 固定部分复用
        governor = get_governor()
        prefix = governor.begin("industry-diagnosis-system-prompt-v1", "fewshot-v1")
        tokens = count_tokens(query) + sum(count_tokens(h["content"]) for h in compressed)
        governor.tracker.record("knowledge_retrieval", config.LLM_MODEL,
                                tokens, 0, cached=prefix["hit"],
                                latency_ms=span.get("duration_ms", 0))

        span["evidence_digest"] = f"top3={[h.section for h in hits]}"
        span["tokens"] = tokens
        return _bump(state, "knowledge_retrieval", {
            "hits": [hit.model_dump() for hit in hits],
            "compressed_hits": compressed,
            "compression": stats,
            "memory_hits": memory_hits,
            "tool_calls": state.get("tool_calls", 0) + 1,
        })


def graph_node(state: dict) -> dict:
    """Neo4j 图谱查询节点：获取设备-部件-故障码-根因关系。"""
    with node_span(state["trace_id"], "knowledge_graph_query") as span:
        result = get_kg().query(state["device_id"], state["fault_code"])
        span["evidence_digest"] = f"relations={len(result.relations)}, causes={len(result.candidate_causes)}"
        return _bump(state, "knowledge_graph_query", {
            "graph_result": result.model_dump(),
            "tool_calls": state.get("tool_calls", 0) + 1,
        })


def scada_node(state: dict) -> dict:
    """SCADA 实时数据节点：异步并发采集 + 超时/重试/降级 + Quality Flag。"""
    with node_span(state["trace_id"], "scada_query") as span:
        snapshot = get_scada().fetch_snapshot_sync(state["device_id"], state.get("scada_mode", "normal"))
        # 依据阈值标注超限：默认“大于预警值即超限”，欠压类测点使用 compare=lte
        for point in snapshot["points"]:
            warning = point.get("warning_threshold")
            value = point.get("value")
            if warning is None or value is None:
                point["exceeded"] = False
                continue
            direction = point.get("compare", "gte")
            if direction == "lte":
                point["exceeded"] = value <= warning
            else:
                point["exceeded"] = value >= warning
        span["evidence_digest"] = f"data_status={snapshot['data_status']}, points={len(snapshot['points'])}"
        return _bump(state, "scada_query", {
            "scada": snapshot,
            "tool_calls": state.get("tool_calls", 0) + 1,
        })
