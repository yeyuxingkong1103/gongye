# -*- coding: utf-8 -*-
"""知识飞轮路由：待审提案、审核、回滚与图谱查询。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.api.container import ServiceContainer
from src.api.schemas import KnowledgeReviewRequest, RollbackRequest
from src.api.security import get_container, require_role

router = APIRouter(prefix="/api/v1/knowledge", tags=["知识飞轮"])


@router.get("/pending", summary="待审核知识提案列表")
async def pending(c: ServiceContainer = Depends(get_container)):
    return {"ok": True, "items": c.flywheel.list_pending(),
            "stats": c.flywheel.stats()}


@router.post("/review", summary="专家审核知识提案")
async def review(req: KnowledgeReviewRequest,
                 c: ServiceContainer = Depends(get_container)):
    require_role(req.role, ("expert", "admin"))
    result = c.flywheel.review(req.proposal_id, req.reviewer, req.role,
                               req.approve, req.comment)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/rollback", summary="一键回滚知识版本")
async def rollback(req: RollbackRequest,
                   c: ServiceContainer = Depends(get_container)):
    require_role(req.role, ("expert", "admin"))
    result = c.flywheel.rollback(req.version, req.operator, req.role)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.get("/stats", summary="飞轮统计")
async def stats(c: ServiceContainer = Depends(get_container)):
    return {"ok": True, "stats": c.flywheel.stats()}


@router.get("/graph", summary="知识图谱子图查询")
async def graph(fault_code: str | None = None, device: str | None = None,
                c: ServiceContainer = Depends(get_container)):
    result = c.agent.kg.query(fault_code=fault_code, device=device)
    return {"ok": True, **result}
