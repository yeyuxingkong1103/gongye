# -*- coding: utf-8 -*-
"""FastAPI 路由：登录/诊断/工单/备件/设备/离线同步/Webhook/管理/健康检查。

权限一律在**服务端**校验（`Authz` 依赖注入），客户端不能自报角色/基地。
错误统一结构：{"error": 错误码, "detail": 中文说明, "request_id": ...}，
前端按错误码做提示与降级，不解析中文文案。
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from ..runtime import config as cfg
from ..runtime import env
from ..runtime.audit import AUDIT
from ..runtime.observability import OBS
from ..runtime.tokens import TOKENS
from ..integration.rbac import (AccessDenied, Principal, assert_device_access,
                                assert_write, scada_allowed)

router = APIRouter()


# ---------------------------------------------------------------------------
# 依赖：从 Bearer 令牌解主体（中间件已解析过一次，这里复用）
# ---------------------------------------------------------------------------
def current_principal(request: Request) -> Principal:
    p = getattr(request.state, "principal", None)
    if not p:
        raise HTTPException(status_code=401, detail={"error": "UNAUTHORIZED",
                                                     "detail": "缺少或无效的访问令牌"})
    return p


def _deny(exc: AccessDenied, request: Request) -> HTTPException:
    return HTTPException(status_code=403, detail={
        "error": exc.code, "detail": exc.reason,
        "request_id": getattr(request.state, "request_id", "")})


# ---------------------------------------------------------------------------
# 基础
# ---------------------------------------------------------------------------
@router.get("/health")
def health():
    return {"status": "ok", "service": "agent-diag", "version": __import__("src").__version__,
            "run_id": env.RUN_ID, "env": env.DEPLOY_ENV, "at": env.now_iso()}


@router.get("/health/deps")
def health_deps():
    from ..inference.client import CENTER, EDGE
    from ..runtime.config import check_production_ready
    deps = {"vllm_center": CENTER.health(), "vllm_edge": EDGE.health()}
    deps["external"] = {s: {"mode": "MOCK（无真实环境时合规）", "data_status": "MOCK"}
                        for s in ("scada", "erp", "eam")}
    deps["production_ready"] = check_production_ready()
    ok = all(d.get("ok", True) for k, d in deps.items()
             if k in ("vllm_center", "vllm_edge"))
    return {"ok": ok, "deps": deps}


@router.get("/api/meta")
def meta():
    """前端启动时拉取：角色能力、终端能力、离线能力、版本信息（无敏感数据）。"""
    envs = cfg.environments()
    return {"version": __import__("src").__version__, "build": env.DEPLOY_TAG or "dev",
            "kb_version": env.KB_VERSION, "model_version": env.MODEL_VERSION,
            "roles": {k: {"name": v["name"], "terminal": v["terminal"]}
                      for k, v in envs["roles"].items()},
            "terminals": envs["terminals"], "offline": envs["offline"],
            "sites": {k: v["name"] for k, v in envs["sites"].items()}}


@router.post("/api/auth/login")
def login(payload: dict = Body(...)):
    """演示用登录：签发内部令牌（生产应接入客户 AD/LDAP，本工单只做令牌生命周期）。"""
    subject = (payload.get("username") or "").strip()
    role = (payload.get("role") or "technician").strip()
    site = (payload.get("site") or "East_China").strip()
    if not subject:
        raise HTTPException(400, {"error": "BAD_REQUEST", "detail": "username 必填"})
    if role not in cfg.environments()["roles"]:
        raise HTTPException(400, {"error": "BAD_ROLE", "detail": "角色不在白名单"})
    t = TOKENS.issue(subject=subject, role=role, site_id=site,
                     scope=["read", "write"] if role != "technician" else ["read"],
                     ttl_minutes=int(__import__("os").environ.get("JWT_TTL_MINUTES", "30")),
                     actor="login")
    return {"access_token": t["token"], "token_type": "Bearer",
            "expires_in": t["expires_in"], "role": role, "site": site,
            "terminal_profile": {"technician": ["PC", "PAD", "Phone"],
                                 "supervisor": ["PC", "PAD"],
                                 "expert": ["PC", "PAD"],
                                 "manager": ["PC"], "admin": ["PC"]}.get(role, ["PC"])}


# ---------------------------------------------------------------------------
# 诊断（核心接口：多端共用）
# ---------------------------------------------------------------------------
@router.post("/api/diagnose")
def diagnose(payload: dict = Body(...), request: Request = None,
             principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    query = (payload.get("query") or "").strip()
    device_id = payload.get("device_id") or "EQ-PORT-CRANE-03"
    terminal = payload.get("terminal") or "PC"
    offline = bool(payload.get("offline_mode"))
    if not query:
        raise HTTPException(400, {"error": "BAD_REQUEST", "detail": "query 必填"})
    try:
        assert_device_access(principal, device_id,
                             workorder_id=payload.get("workorder_id"),
                             collaboration=payload.get("collaboration"))
    except AccessDenied as exc:
        raise _deny(exc, request)
    try:
        return ORCHESTRATOR.diagnose(query=query, device_id=device_id,
                                    site_id=principal.site_id, terminal=terminal,
                                    principal=principal, offline_mode=offline,
                                    trace_id=getattr(request.state, "trace_id", ""))
    except RuntimeError as exc:
        if "TOO_MANY_INFLIGHT" in str(exc):
            raise HTTPException(429, {"error": "TOO_MANY_REQUESTS",
                                      "detail": "并发已满，请稍后重试（快速失败保护）",
                                      "retry_after_s": 1})
        raise


@router.get("/api/diagnose/{session_id}")
def diagnose_status(session_id: str, principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    rec = ORCHESTRATOR.get_session(session_id)
    if not rec:
        raise HTTPException(404, {"error": "NOT_FOUND", "detail": "会话不存在或已过期"})
    if rec.get("site_id") != principal.site_id and principal.role not in ("expert", "admin"):
        raise HTTPException(403, {"error": "CROSS_SITE_DENIED", "detail": "跨基地读取被拒绝"})
    return rec


# ---------------------------------------------------------------------------
# 工单（查看 / 状态流转 / 维修回填 / 专家审核）
# ---------------------------------------------------------------------------
@router.get("/api/workorders")
def list_workorders(principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    rows = ORCHESTRATOR.list_workorders(site_id=principal.site_id, role=principal.role)
    return {"total": len(rows), "items": rows,
            "data_status": "MOCK（EAM 未接入真实环境）"}


@router.get("/api/workorders/{workorder_id}")
def get_workorder(workorder_id: str, principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    row = ORCHESTRATOR.get_workorder(workorder_id)
    if not row:
        raise HTTPException(404, {"error": "NOT_FOUND", "detail": "工单不存在"})
    if row.get("site_id") not in (principal.site_id, None) and \
            principal.role not in ("expert", "admin"):
        raise HTTPException(403, {"error": "CROSS_SITE_DENIED",
                                  "detail": "跨基地工单读取需专家/协同授权"})
    return row


@router.post("/api/workorders")
def create_workorder(payload: dict = Body(...), request: Request = None,
                     principal: Principal = Depends(current_principal)):
    """由诊断会话建单（写 EAM）：必须主管/专家权限，且 EAM 写操作需审批链。"""
    from ..pipeline.service import ORCHESTRATOR
    session_id = payload.get("session_id") or ""
    if not session_id:
        raise HTTPException(400, {"error": "BAD_REQUEST", "detail": "session_id 必填"})
    try:
        chk = assert_write(principal, "eam_create_workorder",
                           approved_by=payload.get("approved_by") or principal.subject,
                           approver_role=payload.get("approver_role") or principal.role)
    except AccessDenied as exc:
        raise _deny(exc, request)
    if not chk.get("allowed"):
        raise HTTPException(428, {"error": chk.get("code", "APPROVAL_REQUIRED"),
                                 "detail": chk.get("reason", "")})
    try:
        return ORCHESTRATOR.create_workorder(session_id, principal)
    except KeyError as exc:
        raise HTTPException(404, {"error": "NOT_FOUND", "detail": str(exc)})


@router.post("/api/workorders/{workorder_id}/transition")
def transition(workorder_id: str, payload: dict = Body(...), request: Request = None,
               principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    to_status = payload.get("to_status") or ""
    action = ("workorder_transition:维修中→待审核" if principal.role == "technician"
              else "eam_transition_status")
    try:
        chk = assert_write(principal, action, approved_by=payload.get("approved_by"),
                           approver_role=payload.get("approver_role"))
    except AccessDenied as exc:
        raise _deny(exc, request)
    if not chk.get("allowed"):
        raise HTTPException(428, {"error": chk.get("code", "APPROVAL_REQUIRED"),
                                  "detail": chk.get("reason", "")})
    return ORCHESTRATOR.transition(workorder_id, to_status, principal)


@router.post("/api/workorders/{workorder_id}/feedback")
def feedback(workorder_id: str, payload: dict = Body(...), request: Request = None,
             principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    try:
        assert_write(principal, "workorder_feedback")
    except AccessDenied as exc:
        raise _deny(exc, request)
    return ORCHESTRATOR.feedback(workorder_id, payload, principal)


@router.post("/api/workorders/{workorder_id}/review")
def review(workorder_id: str, payload: dict = Body(...), request: Request = None,
           principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    decision = (payload.get("decision") or "").lower()
    action = {"approve": "review_approve", "return": "review_return",
              "reject": "review_reject"}.get(decision)
    if not action:
        raise HTTPException(400, {"error": "BAD_REQUEST",
                                  "detail": "decision 必须是 approve/return/reject"})
    try:
        assert_write(principal, action)
    except AccessDenied as exc:
        raise _deny(exc, request)
    return ORCHESTRATOR.review(workorder_id, decision, payload, principal)


# ---------------------------------------------------------------------------
# 备件 / 设备（弱网离线时可读缓存版本）
# ---------------------------------------------------------------------------
@router.get("/api/spares")
def spares(part_no: str = None, principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    return ORCHESTRATOR.spare_info(part_no, principal)


@router.get("/api/devices/{device_id}")
def device(device_id: str, request: Request = None,
           principal: Principal = Depends(current_principal)):
    from ..pipeline.service import ORCHESTRATOR
    try:
        assert_device_access(principal, device_id)
    except AccessDenied as exc:
        raise _deny(exc, request)
    return ORCHESTRATOR.device_card(device_id)


# ---------------------------------------------------------------------------
# 离线同步（任务4-14：弱网/断网容错）
# ---------------------------------------------------------------------------
@router.post("/api/sync/batch")
def sync_batch(payload: dict = Body(...), request: Request = None,
               principal: Principal = Depends(current_principal)):
    """客户端回传离线期间的操作（建单草稿/回填/状态确认），服务端按
    `client_request_id` 幂等去重，冲突以服务端 updated_at 为准并保留冲突副本。"""
    from ..pipeline.service import ORCHESTRATOR
    ops = payload.get("operations") or []
    if not isinstance(ops, list) or not ops:
        raise HTTPException(400, {"error": "BAD_REQUEST", "detail": "operations 不能为空"})
    return ORCHESTRATOR.sync_batch(ops, principal)


@router.get("/api/sync/snapshot")
def sync_snapshot(device_id: str = None, principal: Principal = Depends(current_principal)):
    """断网前预取：返回可离线使用的知识与工单快照（带 as_of 时间戳，绝不冒充实时）。"""
    from ..pipeline.service import ORCHESTRATOR
    if device_id:
        try:
            assert_device_access(principal, device_id)
        except AccessDenied as exc:
            raise _deny(exc, request=None)
    return ORCHESTRATOR.offline_snapshot(device_id, principal)


# ---------------------------------------------------------------------------
# EAM Webhook（P1-11：验签 + event_id 幂等）
# ---------------------------------------------------------------------------
@router.post("/api/webhooks/eam/workorder-status")
async def eam_webhook(request: Request,
                      x_eam_signature: str = Header(default=""),
                      x_eam_timestamp: str = Header(default="")):
    from ..integration.webhook import WEBHOOK
    body = await request.body()
    res = WEBHOOK.receive(body=body, signature=x_eam_signature,
                          timestamp=x_eam_timestamp, source="eam")
    status = res.pop("status", 200)
    return JSONResponse(content=res, status_code=status)


# ---------------------------------------------------------------------------
# 管理：令牌轮换/吊销、备份、可观测快照
# ---------------------------------------------------------------------------
@router.post("/api/admin/tokens/rotate")
def rotate_token(request: Request = None, principal: Principal = Depends(current_principal)):
    from ..integration.rbac import assert_write
    try:
        assert_write(principal, "token_revoke")
    except AccessDenied as exc:
        raise _deny(exc, request)
    return TOKENS.rotate(actor=principal.subject)


@router.post("/api/admin/tokens/{jti}/revoke")
def revoke_token(jti: str, request: Request = None, payload: dict = Body(default={}),
                 principal: Principal = Depends(current_principal)):
    from ..integration.rbac import assert_write
    try:
        assert_write(principal, "token_revoke")
    except AccessDenied as exc:
        raise _deny(exc, request)
    return TOKENS.revoke(jti, reason=payload.get("reason", "admin"), actor=principal.subject)


@router.post("/api/admin/profile")
def switch_profile(payload: dict = Body(...), request: Request = None,
                   principal: Principal = Depends(current_principal)):
    """切换运行时档位（B0/B1/OPT）。仅限压测与灰度验证使用，需管理员类权限。"""
    from ..pipeline.service import ORCHESTRATOR
    from ..runtime.rbac_bridge import assert_admin_write
    name = (payload.get("profile") or "").upper()
    if name not in ("B0", "B1", "OPT"):
        raise HTTPException(400, {"error": "BAD_PROFILE",
                                  "detail": "profile 必须是 B0 / B1 / OPT"})
    chk = assert_admin_write(principal, "config_manage")
    if not chk.get("allowed"):
        raise HTTPException(428, {"error": chk.get("code"), "detail": chk.get("reason")})
    ORCHESTRATOR.set_profile(name)
    from ..inference.cache import CACHE
    CACHE.clear()
    return {"profile": name, "applied": ORCHESTRATOR.profile,
            "cache_enabled": CACHE.enabled, "at": env.now_iso()}


@router.get("/api/admin/metrics")
def metrics(principal: Principal = Depends(current_principal)):
    from ..runtime.observability import evaluate_alerts
    snap = OBS.snapshot()
    rules = cfg.observability()["alert_rules"]
    budget = cfg.inference()["cost"]["budget"]["daily_cny"]
    return {"metrics": snap, "alerts": evaluate_alerts(snap, rules, budget),
            "audit_chain": AUDIT.verify_chain(), "tokens": TOKENS.stats()}


@router.post("/api/admin/backup")
def backup(payload: dict = Body(default={}), request: Request = None,
           principal: Principal = Depends(current_principal)):
    """触发备份（任务2-17）。管理员的恢复动作需要审批（configs/environments.json）。"""
    from ..runtime import config as cfg_mod
    from ..runtime.rbac_bridge import assert_admin_write
    from ..pipeline.backup import create_backup
    chk = assert_admin_write(principal, "backup_restore")
    if not chk.get("allowed"):
        raise HTTPException(428, {"error": chk.get("code"), "detail": chk.get("reason")})
    return create_backup(label=payload.get("label") or "manual")
