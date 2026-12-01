"""SQLite 诊断、幂等工单、显式状态机和状态审计。"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


class StateConflict(RuntimeError):
    """非法状态迁移或乐观锁冲突。"""


class WorkOrderRepository:
    """每次操作使用独立连接，适配 ThreadingHTTPServer 多线程模型。"""

    TRANSITIONS = {
        "DRAFT": {"PENDING_APPROVAL", "CANCELLED"},
        "PENDING_APPROVAL": {"APPROVED", "CANCELLED"},
        "APPROVED": {"ASSIGNED", "CANCELLED"},
        "ASSIGNED": {"IN_PROGRESS", "CANCELLED"},
        "IN_PROGRESS": {"PENDING_REVIEW", "CANCELLED"},
        "PENDING_REVIEW": {"COMPLETED", "IN_PROGRESS"},
        "COMPLETED": set(),
        "CANCELLED": set(),
    }

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.Lock()
        self._migrate()

    def _connect(self) -> sqlite3.Connection:
        """启用外键、WAL 和行工厂；写操作超时五秒避免永久等待。"""
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _migrate(self) -> None:
        """幂等创建表和唯一索引，原数据库可重复启动升级。"""
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS diagnoses (
                    diagnosis_id TEXT PRIMARY KEY,
                    equipment_code TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS work_orders (
                    work_order_id TEXT PRIMARY KEY,
                    diagnosis_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    assignee TEXT,
                    required_parts TEXT NOT NULL,
                    status TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(diagnosis_id) REFERENCES diagnoses(diagnosis_id)
                );
                CREATE TABLE IF NOT EXISTS work_order_audit (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    work_order_id TEXT NOT NULL,
                    from_status TEXT NOT NULL,
                    to_status TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(work_order_id) REFERENCES work_orders(work_order_id)
                );
            """)

    @staticmethod
    def _now() -> str:
        """所有数据库时间使用 UTC ISO 8601，跨平台结果一致。"""
        return datetime.now(timezone.utc).isoformat()

    def save_diagnosis(self, result: dict) -> None:
        """诊断 ID 为主键，相同结果重复保存不会创建新记录。"""
        with self._write_lock, self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO diagnoses(diagnosis_id,equipment_code,status,payload,created_at) VALUES(?,?,?,?,?)",
                (result["diagnosis_id"], result["equipment_code"], result["status"], json.dumps(result, ensure_ascii=False), self._now()),
            )

    def get_diagnosis(self, diagnosis_id: str) -> dict | None:
        """读取完整诊断契约，不存在时返回 None 由 API 转为 404。"""
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM diagnoses WHERE diagnosis_id=?", (diagnosis_id,)).fetchone()
        return json.loads(row["payload"]) if row else None

    @staticmethod
    def _row_to_order(row: sqlite3.Row) -> dict:
        """payload 保存完整业务字段，关系列用于约束和查询。"""
        return json.loads(row["payload"])

    def create_work_order(self, diagnosis: dict, title: str, assignee: str, required_parts: list[str], idempotency_key: str, actor: str) -> tuple[dict, bool]:
        """事务内同时检查诊断状态和幂等键，防止重复建单及绕过安全中断。"""
        if diagnosis["status"] != "COMPLETED":
            raise StateConflict("仅COMPLETED诊断可建单；安全中断或降级结果必须人工处理")
        now = self._now()
        with self._write_lock, self._connect() as connection:
            existing = connection.execute("SELECT payload FROM work_orders WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if existing:
                return self._row_to_order(existing), True
            order_id = f"WO-{datetime.now(timezone.utc):%Y%m%d}-{uuid.uuid4().hex[:8].upper()}"
            order = {
                "work_order_id": order_id,
                "diagnosis_id": diagnosis["diagnosis_id"],
                "equipment_code": diagnosis["equipment_code"],
                "base_id": diagnosis.get("base_id", "BASE-A"),
                "title": title,
                "description": diagnosis["six_elements"]["root_cause"],
                "priority": diagnosis["six_elements"]["severity"],
                "status": "DRAFT",
                "assignee": assignee,
                "required_parts": required_parts,
                "version": 1,
                "idempotency_key": idempotency_key,
                "integration_mode": "MOCK",
                "external_eam_status": "NOT_RUN",
                "created_at": now,
                "updated_at": now,
                "created_by": actor,
            }
            connection.execute(
                "INSERT INTO work_orders(work_order_id,diagnosis_id,title,assignee,required_parts,status,version,idempotency_key,payload,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (order_id, order["diagnosis_id"], title, assignee, json.dumps(required_parts, ensure_ascii=False), "DRAFT", 1, idempotency_key, json.dumps(order, ensure_ascii=False), now, now),
            )
            connection.execute(
                "INSERT INTO work_order_audit(work_order_id,from_status,to_status,actor,reason,created_at) VALUES(?,?,?,?,?,?)",
                (order_id, "NONE", "DRAFT", actor, "诊断审核通过，创建本地工单", now),
            )
        return order, False

    def list_work_orders(self) -> list[dict]:
        """按创建时间倒序返回真实本地数据，不附带预置演示工单。"""
        with self._connect() as connection:
            rows = connection.execute("SELECT payload FROM work_orders ORDER BY created_at DESC LIMIT 200").fetchall()
        return [self._row_to_order(row) for row in rows]

    def get_work_order(self, order_id: str) -> dict | None:
        """读取单个工单并关联完整审计轨迹。"""
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM work_orders WHERE work_order_id=?", (order_id,)).fetchone()
            if not row:
                return None
            audits = connection.execute(
                "SELECT from_status,to_status,actor,reason,created_at FROM work_order_audit WHERE work_order_id=? ORDER BY audit_id", (order_id,)
            ).fetchall()
        result = self._row_to_order(row)
        result["audit"] = [dict(audit) for audit in audits]
        return result

    def transition(self, order_id: str, target: str, expected_version: int, actor: str, reason: str) -> dict:
        """在同一事务中检查目标、版本并更新审计，避免并发迁移覆盖。"""
        with self._write_lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM work_orders WHERE work_order_id=?", (order_id,)).fetchone()
            if not row:
                raise KeyError(order_id)
            order = self._row_to_order(row)
            if row["version"] != expected_version:
                raise StateConflict(f"VERSION_CONFLICT：当前版本{row['version']}")
            current = row["status"]
            if target not in self.TRANSITIONS.get(current, set()):
                raise StateConflict(f"不允许从{current}迁移到{target}")
            order.update(status=target, version=expected_version + 1, updated_at=self._now())
            changed = connection.execute(
                "UPDATE work_orders SET status=?,version=?,payload=?,updated_at=? WHERE work_order_id=? AND version=?",
                (target, expected_version + 1, json.dumps(order, ensure_ascii=False), order["updated_at"], order_id, expected_version),
            )
            if changed.rowcount != 1:
                raise StateConflict("VERSION_CONFLICT")
            connection.execute(
                "INSERT INTO work_order_audit(work_order_id,from_status,to_status,actor,reason,created_at) VALUES(?,?,?,?,?,?)",
                (order_id, current, target, actor, reason, self._now()),
            )
        return order
