# -*- coding: utf-8 -*-
"""RBAC：按基地、角色、作业资质隔离数据与操作权限。

角色-权限矩阵（最小权限原则）：
- technician  提交自己工单的维修反馈
- supervisor  审批派工、创建/取消本基地工单
- expert      审核维修结果、发布知识
- admin       全部操作（仍受基地约束，跨基地需显式 all_sites）
- viewer      只读

越权尝试一律拒绝，并写入 data/logs/overreach.jsonl 与事件日志（告警）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .config import CONFIG
from .utils import jsonl_append, now_iso
from .errors import PermissionDenied

ROLE_PERMISSIONS: Dict[str, set] = {
    "technician": {"workorder.read", "workorder.feedback"},
    "supervisor": {"workorder.read", "workorder.create", "workorder.cancel",
                   "workorder.dispatch", "workorder.approve", "inventory.read"},
    "expert": {"workorder.read", "workorder.review", "knowledge.publish", "inventory.read"},
    "admin": {"*"},
    "viewer": {"workorder.read", "inventory.read"},
}

# 写操作白名单：必须走审批或高权限，供工具层 requiresApproval 对照
WRITE_ACTIONS = {"workorder.dispatch", "workorder.create", "workorder.cancel",
                 "inventory.deduct", "transfer.submit", "knowledge.publish"}


@dataclass
class Actor:
    """调用主体：接口/工具调用方身份。"""

    user_id: str = "anonymous"
    name: str = "匿名"
    role: str = "viewer"
    site: str = ""
    certificates: List[str] = field(default_factory=list)
    all_sites: bool = False

    def has(self, action: str) -> bool:
        perms = ROLE_PERMISSIONS.get(self.role, set())
        return "*" in perms or action in perms

    def to_dict(self) -> Dict:
        return {"user_id": self.user_id, "name": self.name, "role": self.role,
                "site": self.site, "certificates": list(self.certificates),
                "all_sites": self.all_sites}


class RBAC:
    """权限判定 + 越权审计。"""

    def __init__(self, log_path=None) -> None:
        self.log_path = log_path or (CONFIG.LOG_DIR / "overreach.jsonl")

    def check(self, actor: Actor, action: str, *,
              site: str = "", require_cert: str = "") -> Dict:
        """通过返回审计信息；失败抛 PermissionDenied 并留证。"""
        return self.check_any(actor, [action], site=site, require_cert=require_cert)

    def check_any(self, actor: Actor, actions: List[str], *,
                  site: str = "", require_cert: str = "") -> Dict:
        """满足任一权限即通过（同一动作在不同业务上下文由不同角色执行）。"""
        reasons: List[str] = []
        if not any(actor.has(action) for action in actions):
            reasons.append(f"角色 {actor.role} 无权限 {'/'.join(actions)}")
        if site and not actor.all_sites and actor.site and actor.site != site:
            reasons.append(f"基地越权：主体={actor.site} 目标={site}")
        if require_cert and require_cert not in (actor.certificates or []):
            reasons.append(f"缺少资质：{require_cert}")
        if reasons:
            denial = PermissionDenied("；".join(reasons), details={
                "actor": actor.to_dict(), "action": actions, "site": site,
                "require_cert": require_cert, "reasons": reasons,
            })
            self.record(actor, "/".join(actions), site, reasons)
            raise denial
        return {"actor": actor.user_id, "role": actor.role, "action": actions,
                "site": site, "allowed": True, "checked_at": now_iso()}

    def record(self, actor: Actor, action: str, site: str, reasons: List[str]) -> None:
        jsonl_append(self.log_path, [{
            "alert": "OVERREACH_ATTEMPT", "severity": "WARN", "action": action,
            "site": site, "actor": actor.to_dict(), "reasons": reasons,
            "created_at": now_iso(),
        }])

    def alerts(self, limit: int = 50) -> List[Dict]:
        from .utils import jsonl_read

        return jsonl_read(self.log_path, limit=limit)

    def permissions(self) -> Dict[str, List[str]]:
        return {role: sorted(perms) for role, perms in ROLE_PERMISSIONS.items()}
