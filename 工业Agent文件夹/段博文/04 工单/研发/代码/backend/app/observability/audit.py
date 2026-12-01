"""操作审计：谁、何时、调用了什么、结果如何；日志脱敏后留存，供工单05 审计。"""
from datetime import datetime
from typing import Dict, List, Optional

from app import database
from app.security.redact import safe_detail


class AuditService:
    """审计服务：所有写操作与敏感读操作调用 log()。"""

    @staticmethod
    def log(username: str, role: str, base: str, action: str, method: str = "",
            path: str = "", status_code: int = 200, detail: Optional[Dict] = None) -> None:
        """写入一条审计记录。"""
        database.execute(
            """INSERT INTO audit_logs(ts,username,role,base,action,method,path,status_code,detail)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (datetime.now().isoformat(timespec="seconds"), username or "anonymous", role or "-",
             base or "-", action, method, path, status_code, safe_detail(detail or {})),
        )

    @staticmethod
    def query(limit: int = 100, username: str = "", action: str = "") -> List[Dict]:
        """查询审计日志（管理员）。"""
        sql = "SELECT * FROM audit_logs WHERE 1=1"
        params: List = []
        if username:
            sql += " AND username=?"
            params.append(username)
        if action:
            sql += " AND action=?"
            params.append(action)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return database.query(sql, params)

    @staticmethod
    def summary() -> Dict:
        """审计统计：按动作与状态码汇总。"""
        rows = database.query(
            "SELECT action, COUNT(1) AS c FROM audit_logs GROUP BY action ORDER BY c DESC LIMIT 20")
        denied = database.query_one("SELECT COUNT(1) AS c FROM audit_logs WHERE status_code=403")
        return {"by_action": rows, "denied": int(denied["c"]) if denied else 0}
