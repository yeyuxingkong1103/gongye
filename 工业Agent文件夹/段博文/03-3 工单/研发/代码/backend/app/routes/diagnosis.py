"""
工单03-3 HTTP 接口层。

统一返回 {"code":200,"message":"success","data":...}，便于前端与验收脚本处理。
"""
import json
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from langgraph.types import Command

from app import config
from app.data_loader import get_store
from app.graph.builder import DIAGNOSIS_GRAPH, get_session_state, run_diagnosis
from app.models import DiagnosisRequest, ReviewRequest
from app.multi_agent.supervisor import get_supervisor
from app.services.cache import get_governor
from app.services.memory import get_memory
from app.services.tracing import get_registry
from app.tools.rag import search_knowledge
from app.tools.scada import get_scada

router = APIRouter(prefix="/api/v1")


def ok(data):
    """统一成功响应。"""
    return {"code": 200, "message": "success", "data": data}


@router.get("/health")
def health():
    return ok({"status": "UP", "app": config.APP_NAME, "version": config.APP_VERSION})


@router.get("/meta")
def meta():
    """前端初始化元数据：设备、故障码、示例问题、知识库统计。"""
    store = get_store()
    devices = [{"device_id": d["device_id"], "device_name": d["device_name"],
                "site_name": d["site_name"], "component": d["component"],
                "model": d["model"], "fault_codes": d["fault_codes"]}
               for d in store.graph.get("devices", [])]
    codes = [{"code": code, "name": info["name"], "severity": info.get("severity", "P2")}
             for code, info in store.graph.get("fault_codes", {}).items()]
    return ok({
        "app": config.APP_NAME, "version": config.APP_VERSION,
        "llm_mode": "online" if config.LLM_MODE == "online" else "offline",
        "scada_mode": config.SCADA_MODE,
        "review_threshold": config.CONFIDENCE_REVIEW_THRESHOLD,
        "high_threshold": config.CONFIDENCE_HIGH_THRESHOLD,
        "max_steps": config.MAX_STEPS, "max_tool_calls": config.MAX_TOOL_CALLS,
        "devices": devices, "fault_codes": codes,
        "kb_chunks": len(store.kb_chunks),
        "samples": [
            "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因并给出维修步骤",
            "门机03号主起升变频器报ERR04，启动就跳闸",
            "二车间3#驱动变频器报F0004过温预警，怎么处理",
            "主输送线3#电机轴承温度高还有异音",
        ],
    })


@router.post("/diagnosis")
def diagnose(request: DiagnosisRequest):
    """执行故障诊断（单体 / 多 Agent 两种模式）。"""
    if request.mode not in ("single", "multi"):
        raise HTTPException(status_code=400, detail="mode 仅支持 single / multi")
    try:
        if request.mode == "multi":
            result = get_supervisor().run(request.query, request.device_id, request.session_id,
                                          request.scada_mode, request.auto_review)
        else:
            result = run_diagnosis(request.query, request.device_id, request.session_id,
                                   "single", request.scada_mode, request.auto_review)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"诊断执行失败：{exc}")
    state = result["state"]
    return ok({
        "session_id": result["session_id"],
        "trace_id": result.get("trace_id"),
        "interrupted": result.get("interrupted", False),
        "interrupt_payload": _serialize(result.get("interrupt_payload")),
        "status": state.get("status"),
        "diagnosis": state.get("diagnosis"),
        "compression": state.get("compression"),
        "steps": state.get("step_count", 0),
        "tool_calls": state.get("tool_calls", 0),
    })


def _serialize(payload):
    """把 LangGraph Interrupt 对象转为可 JSON 序列化的字典。"""
    if payload is None:
        return None
    try:
        return json.loads(json.dumps(payload, default=str))
    except Exception:
        return str(payload)


@router.get("/diagnosis/{session_id}/state")
def session_state(session_id: str):
    """查询会话检查点状态（支持中断后查看进度）。"""
    state = get_session_state(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="会话不存在或已过期")
    return ok({"session_id": session_id, "status": state.get("status"),
               "current_node": state.get("current_node"), "step_count": state.get("step_count"),
               "review": state.get("review"), "diagnosis": state.get("diagnosis")})


@router.post("/diagnosis/{session_id}/review")
def submit_review(session_id: str, request: ReviewRequest):
    """人工审核提交后从 Checkpoint 恢复执行（LangGraph Command(resume)）。"""
    state = get_session_state(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="会话不存在或已过期")
    if state.get("diagnosis"):
        return ok({"message": "该会话已完成，无需再次审核", "diagnosis": state["diagnosis"]})
    payload = {"decision": request.decision, "reviewer": request.reviewer, "comment": request.comment}
    result = DIAGNOSIS_GRAPH.invoke(Command(resume=payload),
                                    config={"configurable": {"thread_id": session_id}})
    collector = get_registry().get(state.get("trace_id", ""))
    if collector:
        collector.finish(result.get("status", "OK"))
    return ok({"session_id": session_id, "status": result.get("status"),
               "diagnosis": result.get("diagnosis")})


@router.get("/scada/points")
def scada_points(device_id: str = Query("EQ-PORT-CRANE-03"), mode: str = Query("normal")):
    """直接读取设备测点快照（前端右侧实时面板使用）。"""
    snapshot = get_scada().fetch_snapshot_sync(device_id, mode)
    return ok(snapshot)


@router.get("/knowledge/search")
def knowledge_search(q: str = Query(..., min_length=2), k: int = Query(3, ge=1, le=10)):
    """知识库混合检索调试接口。"""
    hits = search_knowledge(q, k=k)
    return ok({"query": q, "hits": [hit.model_dump() for hit in hits]})


@router.get("/memory/{device_id}")
def device_memory(device_id: str, q: str = Query("历史故障")):
    """长期记忆检索示例：新会话中检索该设备历史故障。"""
    memory = get_memory()
    return ok({
        "device_id": device_id,
        "long_term": memory.long.search(device_id, q, top_k=5),
        "episodic": memory.episodic.list(device_id)[-5:],
        "source_type": "MEMORY",
    })


@router.get("/trace/{trace_id}")
def trace_detail(trace_id: str):
    """查询统一 Trace：节点耗时、状态、Token、证据摘要。"""
    return ok(get_registry().load(trace_id))


@router.get("/cost/report")
def cost_report():
    """Token 成本报表：调用次数、缓存命中、单次成本。"""
    return ok(get_governor().snapshot())
