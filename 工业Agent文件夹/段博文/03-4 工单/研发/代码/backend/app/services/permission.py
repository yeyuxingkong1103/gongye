"""
工单03-4 权限控制：按基地、角色、作业资质隔离数据与操作。

所有越权尝试都会写入审计日志并标记 alert=true，供安全监控与答辩演示。
"""
import json
from datetime import datetime

from app import config


class PermissionDenied(Exception):
    """权限不足异常，由接口层转换为 403。"""


class PermissionService:
    def __init__(self):
        self.log_file = config.LOG_DIR / "audit.jsonl"

    def role_permissions(self, role: str):
        return config.ROLE_PERMISSIONS.get(role, set())

    def check(self, role: str, action: str, site: str = None, target_site: str = None) -> None:
        """校验角色动作权限与基地数据范围；失败时记录告警并抛异常。"""
        permissions = self.role_permissions(role)
        allowed = "*" in permissions or action in permissions
        reason = ""
        if not allowed:
            reason = f"角色 {role} 无动作权限 {action}"
        if allowed and role != "admin" and site and target_site and site != target_site:
            allowed = False
            reason = f"角色 {role} 仅能操作本基地（{site}），目标基地为 {target_site}"
        if not allowed:
            self._audit(role, action, site, target_site, reason, alert=True)
            raise PermissionDenied(reason)
        self._audit(role, action, site, target_site, "allowed", alert=False)

    def _audit(self, role, action, site, target_site, result, alert):
        record = {"timestamp": datetime.now().isoformat(), "role": role, "action": action,
                  "site": site, "target_site": target_site, "result": result, "alert": alert}
        with open(self.log_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def denied_attempts(self) -> list:
        """读取越权告警记录，供前端安全面板展示。"""
        if not self.log_file.exists():
            return []
        rows = [json.loads(line) for line in self.log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [row for row in rows if row.get("alert")]


_service = None


def get_permission() -> PermissionService:
    global _service
    if _service is None:
        _service = PermissionService()
    return _service
