# -*- coding: utf-8 -*-
"""工单路由：创建、审批、派工、状态流转、维修反馈。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.api.container import ServiceContainer
from src.api.schemas import (FeedbackRequest, WorkOrderActionRequest,
                             WorkOrderCreateRequest)
from src.api.security import get_container, require_role

router = APIRouter(prefix="/api/v1/workorder", tags=["工单"])


@router.post("", summary="由诊断结果创建工单（幂等）")
async def create_workorder(req: WorkOrderCreateRequest,
                           c: ServiceContainer = Depends(get_container)) -> Dict[str, Any]:
    # 安全红线：技师等低权限角色不得直接建单/审批/派工
    require_role(req.operator_role, ("supervisor", "admin"))
    result = await c.workorders.create(
        diagnosis=req.diagnosis, device_id=req.device_id, site_id=req.site_id,
        operator=req.operator, urgency_level=req.urgency_level, approved_by=req.approved_by)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.get("/{workorder_id}", summary="工单详情与审计事件")
async def get_workorder(workorder_id: str, c: ServiceContainer = Depends(get_container)):
    data = c.workorders.get(workorder_id)
    if not data:
        raise HTTPException(status_code=404, detail="工单不存在")
    return {"ok": True, **data}


@router.post("/{workorder_id}/approve", summary="主管审批并派工")
async def approve(workorder_id: str, req: WorkOrderActionRequest,
                  c: ServiceContainer = Depends(get_container)):
    require_role(req.role, ("supervisor", "admin"))
    result = await c.workorders.approve_and_dispatch(workorder_id, req.operator, req.role)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/{workorder_id}/transition", summary="工单状态流转")
async def transition(workorder_id: str, req: WorkOrderActionRequest,
                     c: ServiceContainer = Depends(get_container)):
    if not req.target:
        raise HTTPException(status_code=422, detail="缺少 target 状态")
    result = c.workorders.transition(workorder_id, req.target, req.operator,
                                     req.role, req.reason)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/{workorder_id}/feedback", summary="提交维修反馈（进入待审核队列）")
async def submit_feedback(workorder_id: str, req: FeedbackRequest,
                          c: ServiceContainer = Depends(get_container)):
    data = c.workorders.get(workorder_id)
    if not data:
        raise HTTPException(status_code=404, detail="工单不存在")
    payload = (data.get("events") or [{}])[0].get("payload", {})
    diagnosis = {
        "trace_id": payload.get("trace_id", ""),
        "confidence_score": data["workorder"].get("confidence"),
        "fault_classification": {
            "device_id": data["workorder"].get("device_id"),
            "fault_code": data["workorder"].get("fault_code"),
            "fault_type": data["workorder"].get("fault_type"),
        },
    }
    result = c.flywheel.submit(workorder_id, diagnosis, req.operator,
                               req.actual_root_cause, req.resolution, req.parts_used)
    return result
