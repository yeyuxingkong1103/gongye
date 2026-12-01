# -*- coding: utf-8 -*-
"""诊断与检索路由。"""

from __future__ import annotations

import time
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.api.container import ServiceContainer
from src.api.schemas import (DiagnoseRequest, DiagnoseResponse, ReviewRequest,
                             RetrieveRequest)
from src.api.security import get_container, require_role


router = APIRouter(prefix="/api/v1", tags=["诊断"])


@router.post("/diagnose", response_model=DiagnoseResponse, summary="故障智能诊断")
async def diagnose(req: DiagnoseRequest,
                   c: ServiceContainer = Depends(get_container)) -> Dict[str, Any]:
    """执行完整诊断链路，返回六要素 JSON、Trace 与人工审核标记。"""
    t0 = time.perf_counter()
    try:
        if req.agent_mode == "multi":
            result = await c.multi_agent.run(
                query=req.query, session_id=req.session_id, device_id=req.device_id,
                site_id=req.site_id, user_role=req.user_role)
        else:
            result = await c.agent.run(
                query=req.query, session_id=req.session_id, device_id=req.device_id,
                site_id=req.site_id, user_role=req.user_role)
    except Exception as exc:                             # noqa: BLE001
        c.record((time.perf_counter() - t0) * 1000, error=True)
        raise HTTPException(status_code=500, detail=f"诊断执行失败: {exc}") from exc
    elapsed = round((time.perf_counter() - t0) * 1000, 2)
    c.record(elapsed)
    return {
        "ok": True,
        "trace_id": result.get("trace_id", ""),
        "need_human_review": bool(result.get("need_human_review")),
        "elapsed_ms": elapsed,
        "result": result.get("output", {}),
        "trace": result.get("trace", {}),
        "agent_mode": req.agent_mode,
        "handoff_count": int(result.get("handoff_count", 0)),
        "handoffs": result.get("handoffs", []) if req.agent_mode == "multi" else [],
    }


@router.get("/trace/{trace_id}", summary="查询全链路 Trace")
async def get_trace(trace_id: str, c: ServiceContainer = Depends(get_container)):
    spans = c.agent.trace.query(trace_id)
    if not spans:
        raise HTTPException(status_code=404, detail="Trace 不存在")
    return {"ok": True, "trace_id": trace_id,
            "summary": c.agent.trace.summary(trace_id), "spans": spans}


@router.post("/diagnose/{trace_id}/review", summary="人工审核与恢复执行")
async def review(trace_id: str, req: ReviewRequest,
                 c: ServiceContainer = Depends(get_container)):
    require_role(req.role, ("supervisor", "expert", "admin"))
    state = c.agent.load_checkpoint(trace_id)
    if not state:
        raise HTTPException(status_code=404, detail="审核快照不存在或已处理")
    state["human_review"] = {
        "status": "APPROVED" if req.approved else "REJECTED",
        "reviewer": req.reviewer, "role": req.role,
        "comment": req.comment, "reviewed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    state["need_human_review"] = False if req.approved else True
    if not req.approved:
        state["review_reason"] = state.get("review_reason", "") + "；主管驳回"
        state["repair_steps"] = []
    output = c.agent.nodes.output(state)["output"]
    return {"ok": True, "trace_id": trace_id, "result": output,
            "human_review": state["human_review"]}


@router.post("/retrieve", summary="混合检索（白盒）")
async def retrieve(req: RetrieveRequest, c: ServiceContainer = Depends(get_container)):
    """独立检索接口，返回各路分数与耗时，供调试与评测使用。"""
    if req.scheme != c.agent.retriever.scheme:
        from src.retrieval.hybrid import HybridRetriever
        retriever = HybridRetriever(req.scheme)
    else:
        retriever = c.agent.retriever
    out = await retriever.retrieve(req.query, top_k=req.top_k)
    return {"ok": True, **out}


@router.get("/inventory", summary="备件库存查询")
async def inventory(part_no: str, site_id: str = "East_China",
                    c: ServiceContainer = Depends(get_container)):
    data = await c.erp.query_spare_inventory(part_no, site_id)
    return {"ok": True, "data": data}


@router.get("/stats", summary="运行统计")
async def stats(c: ServiceContainer = Depends(get_container)):
    return {"ok": True, "stats": c.stats()}
