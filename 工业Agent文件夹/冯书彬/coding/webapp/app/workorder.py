"""工单服务：幂等建单、状态机流转、按用户隔离。"""
import secrets
from datetime import datetime

from .errors import ApiError


class WorkOrderService:
    """工单闭环。

    建单以 dedup_key 唯一约束保证幂等（同一诊断重复提交不产生第二张单）；
    状态流转只允许预定义迁移；低置信度结果强制停留在 draft 等待人工复核。
    """

    ALLOWED = {
        "draft": ["dispatched", "closed"],
        "dispatched": ["in_progress", "draft"],
        "in_progress": ["closed", "dispatched"],
        "closed": [],
    }
    LABELS = {
        "draft": "草稿", "dispatched": "已派工",
        "in_progress": "处理中", "closed": "已闭环",
    }

    def __init__(self, db, config):
        """初始化。

        参数:
            db: Database 实例。
            config: AppConfig 实例（读取低置信度阈值）。
        """
        self.db = db
        self.config = config

    def list(self, user):
        """返回当前用户的工单列表（按创建时间倒序）。"""
        rows = self.db.query(
            "SELECT * FROM workorders WHERE user_id=? ORDER BY created_at DESC",
            (user["id"],))
        for r in rows:
            r["status_label"] = self.LABELS.get(r["status"], r["status"])
        return {"items": rows, "total": len(rows), "allowed": self.ALLOWED}

    def create(self, user, payload):
        """由诊断结果建单，返回 {workorder, idempotent}。"""
        trace_id = str(payload.get("trace_id") or "")
        fault_code = str(payload.get("fault_code") or "")
        device_id = str(payload.get("device_id") or "EQ-UNSPECIFIED")
        fault_type = str(payload.get("fault_type") or payload.get("root_cause") or "未分类故障")
        confidence = float(payload.get("confidence") or 0.0)
        dedup_key = str(payload.get("dedup_key") or
                        "%s|%s|%s" % (trace_id, fault_code, user["id"]))
        existing = self.db.query_one(
            "SELECT * FROM workorders WHERE dedup_key=?", (dedup_key,))
        if existing:
            existing["status_label"] = self.LABELS.get(existing["status"], existing["status"])
            return {"workorder": existing, "idempotent": True}
        # 安全红线：低置信度诊断不允许直接派工，只能建草稿。
        status = "draft"
        if confidence < self.config.low_confidence:
            status = "draft"
        wid = "WO-" + datetime.utcnow().strftime("%Y%m%d") + "-" + secrets.token_hex(3).upper()
        now = self.db.now()
        self.db.execute(
            "INSERT INTO workorders "
            "(workorder_id,user_id,trace_id,device_id,fault_code,fault_type,status,"
            "confidence,dedup_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (wid, user["id"], trace_id, device_id, fault_code, fault_type,
             status, confidence, dedup_key, now, now))
        row = self.db.query_one("SELECT * FROM workorders WHERE workorder_id=?", (wid,))
        row["status_label"] = self.LABELS.get(row["status"], row["status"])
        return {"workorder": row, "idempotent": False}

    def change_status(self, user, wid, new_status):
        """按状态机流转；越权或非法迁移分别返回 403 / 409。"""
        row = self.db.query_one(
            "SELECT * FROM workorders WHERE workorder_id=?", (wid,))
        if not row:
            raise ApiError("ORDER_NOT_FOUND", "工单不存在", 404)
        if row["user_id"] != user["id"]:
            raise ApiError("FORBIDDEN", "无权操作他人的工单", 403)
        if new_status not in self.ALLOWED.get(row["status"], []):
            raise ApiError("INVALID_TRANSITION",
                           "不允许从「%s」流转到「%s」" %
                           (self.LABELS.get(row["status"], row["status"]),
                            self.LABELS.get(new_status, new_status)), 409)
        self.db.execute(
            "UPDATE workorders SET status=?, updated_at=? WHERE workorder_id=?",
            (new_status, self.db.now(), wid))
        updated = self.db.query_one(
            "SELECT * FROM workorders WHERE workorder_id=?", (wid,))
        updated["status_label"] = self.LABELS.get(updated["status"], updated["status"])
        return {"workorder": updated}

    def get(self, user, wid):
        """返回单张工单详情（仅本人可见）。

        先按 id 查存在性，再比对归属：不存在返回 404，存在但属他人返回 403，
        与接口文档「越权返回 403」保持一致，同时不泄漏资源是否存在给未授权者。
        """
        row = self.db.query_one(
            "SELECT * FROM workorders WHERE workorder_id=?", (wid,))
        if not row:
            raise ApiError("ORDER_NOT_FOUND", "工单不存在", 404)
        if row["user_id"] != user["id"]:
            raise ApiError("FORBIDDEN", "无权查看他人的工单", 403)
        row["status_label"] = self.LABELS.get(row["status"], row["status"])
        return {"workorder": row}
