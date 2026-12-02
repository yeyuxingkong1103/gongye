"""权限分级（按基地 / 角色 / 作业资质隔离），越权尝试记录告警。

MOCK 用户表：真实企业需接 LDAP/SSO，本实现仅用于验证越权拦截路径。
"""
from __future__ import annotations

from storage import log_alert

USERS = {
    "admin": {"role": "admin", "sites": ["East_China", "South_China", "West_China"], "skills": ["高压电工持证"]},
    "supervisor": {"role": "supervisor", "sites": ["East_China", "South_China"], "skills": ["高压电工持证"]},
    "zhang": {"role": "technician", "sites": ["East_China"], "skills": ["高压电工持证", "变频器维修"]},
    "li": {"role": "technician", "sites": ["East_China"], "skills": ["低压电工", "PLC维修"]},
    "viewer": {"role": "viewer", "sites": [], "skills": []},
}

# 动作 → 允许角色。写操作一律不含 technician/viewer。
ROLE_PERMISSIONS = {
    "create_workorder": ("admin", "supervisor"),
    "submit_repair": ("admin", "supervisor", "technician"),
    "review": ("admin", "supervisor"),
    "approve_dispatch": ("admin", "supervisor"),
    "deduct_inventory": ("admin", "supervisor"),
    "transfer": ("admin", "supervisor"),
}


def require_permission(user: str, action: str, site_id: str | None = None) -> dict:
    """返回 allowed / reason；拒绝时写告警日志（不静默）。"""
    u = USERS.get(user)
    if not u:
        rec = log_alert("UNKNOWN_USER", user, action, {"site_id": site_id})
        return {"allowed": False, "reason": "UNKNOWN_USER", "role": None, "alert": rec}
    allowed_roles = ROLE_PERMISSIONS.get(action, ())
    if u["role"] not in allowed_roles:
        rec = log_alert("ROLE_FORBIDDEN", user, action, {"role": u["role"], "site_id": site_id})
        return {"allowed": False, "reason": "ROLE_FORBIDDEN", "role": u["role"], "alert": rec}
    if site_id and site_id not in u["sites"]:
        rec = log_alert("SITE_FORBIDDEN", user, action, {"role": u["role"], "site_id": site_id})
        return {"allowed": False, "reason": "SITE_FORBIDDEN", "role": u["role"], "alert": rec}
    return {"allowed": True, "reason": "OK", "role": u["role"], "alert": None}


def has_skill(user: str, skill: str) -> bool:
    return skill in USERS.get(user, {}).get("skills", [])
