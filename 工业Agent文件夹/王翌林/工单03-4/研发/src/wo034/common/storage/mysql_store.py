# -*- coding: utf-8 -*-
"""结构化主数据存储：MySQL 语义，本机降级 SQLite。

表结构（与 migrations/001_workorder.sql 对齐）：
- workorder_main  工单主数据，workorder_no / idempotency_key 双唯一约束
- status_log      状态变更流水（变更前值、变更后值、操作人、时间）
- approval        主管审批记录（HITL 留痕）
- event_outbox    领域事件（供 04 Webhook / 05 Trace 消费）

所有写入以 workorder_no 为幂等键：重复创建返回既有工单，不产生重复记录。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Dict, List, Optional

from ..config import CONFIG
from ..utils import now_iso
from .sql_ddl import MYSQL_DDL, SQLITE_DDL

try:  # 可选真实 MySQL
    import pymysql as _pymysql
except Exception:  # pragma: no cover
    _pymysql = None


class WorkOrderDB:
    """工单主数据 + 状态日志 + 审批 + 事件出箱。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else CONFIG.STORE_DIR / "workorder.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = None
        self.backend = "sqlite"
        if CONFIG.MYSQL_HOST and _pymysql is not None:
            try:  # pragma: no cover - 需真实 MySQL
                self.conn = _pymysql.connect(
                    host=CONFIG.MYSQL_HOST, port=CONFIG.MYSQL_PORT, user=CONFIG.MYSQL_USER,
                    password=CONFIG.MYSQL_PASSWORD, database=CONFIG.MYSQL_DB,
                    charset="utf8mb4", autocommit=True)
                self.backend = "mysql"
            except Exception:
                self.conn = None
        if self.conn is None:
            self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
        self._init_schema()

    @property
    def ph(self) -> str:
        return "%s" if self.backend == "mysql" else "?"

    def _init_schema(self) -> None:
        with self._lock:
            for ddl in (MYSQL_DDL if self.backend == "mysql" else SQLITE_DDL):
                self.conn.execute(ddl)
            self.conn.commit()

    def _dict(self, row) -> Dict:
        return dict(row) if row is not None else {}

    def create_workorder(self, row: Dict) -> Dict:
        """幂等插入：workorder_no 冲突时返回既有记录。"""
        cols = ["workorder_id", "workorder_no", "idempotency_key", "source", "site_id",
                "device_id", "fault_type", "fault_code", "status",
                "assigned_technician_id", "assigned_technician_name", "estimated_hours",
                "actual_hours", "urgency_level", "confidence_score", "payload_json",
                "revision", "created_at", "updated_at"]
        values = [row.get(c) for c in cols]
        if isinstance(row.get("payload_json"), (dict, list)):
            values[cols.index("payload_json")] = json.dumps(row["payload_json"],
                                                             ensure_ascii=False)
        with self._lock:
            try:
                sql = (f"INSERT INTO workorder_main ({','.join(cols)}) VALUES "
                       f"({','.join([self.ph] * len(cols))})")
                self.conn.execute(sql, values)
                self.conn.commit()
                return {"inserted": True, "workorder": self.get(row["workorder_id"])}
            except Exception as exc:
                existing = (self.get(row["workorder_id"])
                            or self.get_by_no(row.get("workorder_no", ""))
                            or self.get_by_idempotency(row.get("idempotency_key", "")))
                if existing:
                    return {"inserted": False, "idempotent_replay": True,
                            "workorder": existing, "conflict": str(exc)[:120]}
                raise

    def _query(self, sql: str, params: tuple = ()) -> List[Dict]:
        cur = self.conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def get(self, workorder_id: str) -> Optional[Dict]:
        if not workorder_id:
            return None
        rows = self._query(f"SELECT * FROM workorder_main WHERE workorder_id={self.ph}",
                           (workorder_id,))
        return self._hydrate(rows[0]) if rows else None

    def get_by_no(self, workorder_no: str) -> Optional[Dict]:
        if not workorder_no:
            return None
        rows = self._query(f"SELECT * FROM workorder_main WHERE workorder_no={self.ph}",
                           (workorder_no,))
        return self._hydrate(rows[0]) if rows else None

    def get_by_idempotency(self, key: str) -> Optional[Dict]:
        if not key:
            return None
        rows = self._query(f"SELECT * FROM workorder_main WHERE idempotency_key={self.ph}",
                           (key,))
        return self._hydrate(rows[0]) if rows else None

    @staticmethod
    def _hydrate(row: Dict) -> Dict:
        data = dict(row)
        try:
            data["payload"] = json.loads(data.pop("payload_json") or "{}")
        except Exception:
            data["payload"] = {}
        return data

    def list(self, status: str = "", site_id: str = "", limit: int = 50) -> List[Dict]:
        clauses, params = [], []
        if status:
            clauses.append(f"status={self.ph}")
            params.append(status)
        if site_id:
            clauses.append(f"site_id={self.ph}")
            params.append(site_id)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM workorder_main {where} ORDER BY created_at DESC LIMIT {int(limit)}"
        return [self._hydrate(r) for r in self._query(sql, tuple(params))]

    def update(self, workorder_id: str, fields: Dict) -> Dict:
        allowed = {"status", "assigned_technician_id", "assigned_technician_name",
                   "estimated_hours", "actual_hours", "urgency_level", "site_id",
                   "device_id", "fault_type", "fault_code", "confidence_score",
                   "payload_json"}
        sets, params = [], []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "payload_json" and isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            sets.append(f"{key}={self.ph}")
            params.append(value)
        if not sets:
            return self.get(workorder_id) or {}
        sets.append(f"revision=revision+1")
        sets.append(f"updated_at={self.ph}")
        params.append(now_iso())
        params.append(workorder_id)
        with self._lock:
            self.conn.execute(f"UPDATE workorder_main SET {', '.join(sets)} "
                              f"WHERE workorder_id={self.ph}", tuple(params))
            self.conn.commit()
        return self.get(workorder_id) or {}

    def append_status_log(self, workorder_id: str, from_status: str, to_status: str,
                          action: str, operator: str, role: str, comment: str = "",
                          payload: Optional[Dict] = None) -> Dict:
        cols = ["workorder_id", "from_status", "to_status", "action", "operator",
                "role", "comment", "created_at", "payload_json"]
        values = [workorder_id, from_status, to_status, action, operator, role, comment,
                  now_iso(), json.dumps(payload or {}, ensure_ascii=False)]
        with self._lock:
            sql = (f"INSERT INTO status_log ({','.join(cols)}) VALUES "
                   f"({','.join([self.ph] * len(cols))})")
            self.conn.execute(sql, values)
            self.conn.commit()
        return {"workorder_id": workorder_id, "from_status": from_status,
                "to_status": to_status, "action": action, "operator": operator,
                "role": role, "comment": comment, "created_at": values[7]}

    def status_history(self, workorder_id: str, limit: int = 100) -> List[Dict]:
        return self._query(
            f"SELECT * FROM status_log WHERE workorder_id={self.ph} ORDER BY log_id ASC LIMIT {int(limit)}",
            (workorder_id,))

    def add_approval(self, approval: Dict) -> Dict:
        cols = ["approval_id", "workorder_id", "action", "status", "requested_by",
                "approver", "role", "comment", "created_at", "decided_at", "payload_json"]
        values = []
        for col in cols:
            val = approval.get(col)
            if col == "payload_json":
                val = json.dumps(val or {}, ensure_ascii=False)
            values.append(val)
        with self._lock:
            sql = (f"INSERT INTO approval ({','.join(cols)}) VALUES "
                   f"({','.join([self.ph] * len(cols))})")
            self.conn.execute(sql, values)
            self.conn.commit()
        return approval

    def update_approval(self, approval_id: str, fields: Dict) -> Dict:
        sets, params = [], []
        for key in ("status", "approver", "role", "comment", "decided_at", "payload_json"):
            if key in fields:
                val = fields[key]
                if key == "payload_json" and isinstance(val, (dict, list)):
                    val = json.dumps(val, ensure_ascii=False)
                sets.append(f"{key}={self.ph}")
                params.append(val)
        if not sets:
            return self.get_approval(approval_id) or {}
        params.append(approval_id)
        with self._lock:
            self.conn.execute(f"UPDATE approval SET {', '.join(sets)} "
                              f"WHERE approval_id={self.ph}", tuple(params))
            self.conn.commit()
        return self.get_approval(approval_id) or {}

    def get_approval(self, approval_id: str) -> Optional[Dict]:
        rows = self._query(f"SELECT * FROM approval WHERE approval_id={self.ph}",
                           (approval_id,))
        if not rows:
            return None
        item = dict(rows[0])
        try:
            item["payload"] = json.loads(item.pop("payload_json") or "{}")
        except Exception:
            item["payload"] = {}
        return item

    def list_approvals(self, workorder_id: str) -> List[Dict]:
        rows = self._query(f"SELECT * FROM approval WHERE workorder_id={self.ph} "
                           f"ORDER BY created_at ASC", (workorder_id,))
        for row in rows:
            try:
                row["payload"] = json.loads(row.pop("payload_json") or "{}")
            except Exception:
                row["payload"] = {}
        return rows

    def emit_event(self, event: Dict) -> Dict:
        with self._lock:
            self.conn.execute(
                f"INSERT INTO event_outbox (event_id, event_type, workorder_id, created_at, payload_json) "
                f"VALUES ({self.ph},{self.ph},{self.ph},{self.ph},{self.ph})",
                (event["event_id"], event["event_type"], event.get("workorder_id", ""),
                 event.get("created_at", now_iso()),
                 json.dumps(event.get("payload", {}), ensure_ascii=False)))
            self.conn.commit()
        return event

    def list_events(self, workorder_id: str = "", limit: int = 100) -> List[Dict]:
        if workorder_id:
            rows = self._query(f"SELECT * FROM event_outbox WHERE workorder_id={self.ph} "
                               f"ORDER BY created_at ASC LIMIT {int(limit)}", (workorder_id,))
        else:
            rows = self._query(f"SELECT * FROM event_outbox ORDER BY created_at DESC LIMIT {int(limit)}")
        for row in rows:
            try:
                row["payload"] = json.loads(row.pop("payload_json") or "{}")
            except Exception:
                row["payload"] = {}
        return rows

    def count_like(self, pattern: str) -> int:
        """按工单号前缀计数，用于分配当日基地流水号。"""
        rows = self._query(f"SELECT COUNT(*) AS c FROM workorder_main WHERE workorder_no LIKE {self.ph}",
                           (pattern,))
        return int(rows[0]["c"]) if rows else 0

    def stats(self) -> Dict:
        total = self._query("SELECT COUNT(*) AS c FROM workorder_main")[0]["c"]
        logs = self._query("SELECT COUNT(*) AS c FROM status_log")[0]["c"]
        events = self._query("SELECT COUNT(*) AS c FROM event_outbox")[0]["c"]
        return {"backend": self.backend, "workorders": int(total),
                "status_logs": int(logs), "events": int(events),
                "path": str(self.path) if self.backend == "sqlite" else CONFIG.MYSQL_DB}
