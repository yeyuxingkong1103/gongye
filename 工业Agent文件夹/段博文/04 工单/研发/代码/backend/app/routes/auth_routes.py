"""认证与账号接口：登录、刷新、吊销、当前用户、账号列表。"""
from datetime import datetime
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException

from app import database
from app.models import LoginRequest, RefreshRequest, RevokeRequest
from app.observability.audit import AuditService
from app.security.auth import (authenticate, create_token, decode_token, revoke,
                               verify_password)

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])


@router.post("/login")
def login(body: LoginRequest) -> Dict:
    """账号密码登录，签发 access + refresh 双令牌。"""
    user = database.query_one("SELECT * FROM users WHERE username=?", (body.username,))
    if not user or not verify_password(body.password, user["password_hash"]):
        AuditService.log(body.username, "-", "-", "LOGIN_FAILED", "POST", "/api/v1/auth/login", 401)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if not user["active"]:
        raise HTTPException(status_code=403, detail="账号已停用")
    profile = {"username": user["username"], "role": user["role"], "base": user["base"],
               "display_name": user["display_name"], "skills": user["skills"]}
    access = create_token(profile, "access")
    refresh = create_token(profile, "refresh")
    AuditService.log(user["username"], user["role"], user["base"], "LOGIN", "POST",
                     "/api/v1/auth/login", 200, {"jti": access["jti"]})
    return {"code": 200, "message": "success", "data": {
        "access_token": access["token"], "refresh_token": refresh["token"],
        "token_type": "bearer", "expires_in": access["expires_in"], "user": profile}}


@router.post("/refresh")
def refresh(body: RefreshRequest) -> Dict:
    """刷新令牌并轮换旧 refresh（防止长期复用）。"""
    payload = decode_token(body.refresh_token)
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="请使用刷新令牌")
    user = database.query_one("SELECT * FROM users WHERE username=?", (payload["sub"],))
    if not user or not user["active"]:
        raise HTTPException(status_code=401, detail="账号不存在或已停用")
    revoke(payload["jti"], payload["sub"],
           datetime.fromtimestamp(payload["exp"]).isoformat(timespec="seconds"), "刷新轮换")
    profile = {"username": user["username"], "role": user["role"], "base": user["base"],
               "display_name": user["display_name"], "skills": user["skills"]}
    access, new_refresh = create_token(profile, "access"), create_token(profile, "refresh")
    return {"code": 200, "message": "success", "data": {
        "access_token": access["token"], "refresh_token": new_refresh["token"],
        "token_type": "bearer", "expires_in": access["expires_in"]}}


@router.post("/revoke")
def revoke_token(body: RevokeRequest, user: Dict = Depends(authenticate)) -> Dict:
    """吊销指定 jti（管理员可吊销任意，普通用户仅限本人）。"""
    if user["role"] != "admin" and body.jti != user.get("jti"):
        raise HTTPException(status_code=403, detail="只能吊销本人令牌")
    revoke(body.jti, user["sub"], datetime.now().isoformat(timespec="seconds"), body.reason)
    AuditService.log(user["sub"], user["role"], user["base"], "TOKEN_REVOKE", "POST",
                     "/api/v1/auth/revoke", 200, {"jti": body.jti, "reason": body.reason})
    return {"code": 200, "message": "已吊销", "data": {"jti": body.jti}}


@router.get("/me")
def me(user: Dict = Depends(authenticate)) -> Dict:
    """当前登录用户信息。"""
    row = database.query_one("SELECT username,display_name,role,base,skills FROM users WHERE username=?",
                             (user["sub"],))
    return {"code": 200, "message": "success", "data": row or user}


@router.get("/users")
def list_users(user: Dict = Depends(authenticate)) -> Dict:
    """账号列表（仅管理员）。"""
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可查看账号")
    rows = database.query("SELECT username,display_name,role,base,skills,active FROM users ORDER BY role,username")
    return {"code": 200, "message": "success", "data": rows}
