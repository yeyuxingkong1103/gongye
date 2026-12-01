"""
账号权限与令牌生命周期。

- 密码：PBKDF2-HMAC-SHA256 + 随机盐，不保存明文；
- 令牌：JWT 双令牌（access 2 小时 / refresh 7 天），携带 jti 支持精确吊销与轮换；
- 权限：RBAC 角色 + 基地数据域（ technician 只能看本基地设备）；
- 审计：登录、吊销、越权拒绝均写审计日志。
"""
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app import config, database

bearer = HTTPBearer(auto_error=False)

# 角色权限白名单：诊断所有角色可用；工单创建限技师/工程师/专家/管理员
ROLE_PERMISSIONS: Dict[str, List[str]] = {
    "admin": ["diagnose", "workorder", "review", "audit", "admin", "backup"],
    "engineer": ["diagnose", "workorder", "review", "audit"],
    "expert": ["diagnose", "workorder", "review"],
    "technician": ["diagnose", "workorder"],
    "viewer": ["diagnose"],
}


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """PBKDF2 哈希，返回 salt$digest 便于校验。"""
    salt = salt or os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    """常量时间比较，避免时序侧信道。"""
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return hmac.compare_digest(calc, digest)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_token(user: Dict, kind: str = "access") -> Dict:
    """签发 access/refresh 令牌，refresh 含 rotation 家族标识。"""
    minutes = config.ACCESS_TOKEN_MINUTES if kind == "access" else config.REFRESH_TOKEN_DAYS * 1440
    jti = uuid.uuid4().hex
    payload = {
        "sub": user["username"], "role": user["role"], "base": user["base"],
        "name": user.get("display_name", user["username"]), "type": kind,
        "jti": jti, "iat": int(_now().timestamp()),
        "exp": int((_now() + timedelta(minutes=minutes)).timestamp()),
    }
    token = jwt.encode(payload, config.JWT_SECRET, algorithm=config.JWT_ALG)
    return {"token": token, "jti": jti, "expires_in": minutes * 60, "type": kind}


def decode_token(token: str) -> Dict:
    """解码并校验签名/有效期/吊销状态。"""
    try:
        payload = jwt.decode(token, config.JWT_SECRET, algorithms=[config.JWT_ALG])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="令牌已过期，请刷新")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="令牌无效")
    revoked = database.query_one("SELECT jti FROM token_blacklist WHERE jti=?", (payload.get("jti"),))
    if revoked:
        raise HTTPException(status_code=401, detail="令牌已吊销")
    return payload


def revoke(jti: str, username: str, expires_at: str, reason: str) -> None:
    """吊销令牌：写入黑名单，直至原过期时间。"""
    database.execute(
        """INSERT OR REPLACE INTO token_blacklist(jti,username,revoked_at,expires_at,reason)
           VALUES(?,?,?,?,?)""",
        (jti, username, _now().isoformat(timespec="seconds"), expires_at, reason),
    )


def authenticate(credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)) -> Dict:
    """FastAPI 依赖：解析 Bearer 令牌并返回用户声明。"""
    if credentials is None:
        raise HTTPException(status_code=401, detail="缺少令牌")
    payload = decode_token(credentials.credentials)
    if payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="请使用访问令牌")
    return payload


def require(permission: str):
    """权限依赖工厂：检查角色是否具备指定权限。"""
    def _checker(user: Dict = Depends(authenticate)) -> Dict:
        if permission not in ROLE_PERMISSIONS.get(user.get("role", ""), []):
            raise HTTPException(status_code=403, detail=f"角色 {user.get('role')} 无 {permission} 权限")
        return user
    return _checker


def ensure_base(user: Dict, base: str) -> None:
    """基地数据域校验：非管理员只能访问本基地数据。"""
    if user.get("role") == "admin":
        return
    if user.get("base") != base:
        raise HTTPException(status_code=403, detail="越权访问其他基地数据")


def client_meta(request: Request) -> Dict:
    """提取客户端信息，写审计日志。"""
    return {"ip": request.client.host if request.client else "", "ua": request.headers.get("user-agent", "")[:120]}
