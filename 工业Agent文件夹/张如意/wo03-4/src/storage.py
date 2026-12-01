"""分层存储（降级实现）：SQLite 主数据 + 字典 TTL 队列/状态缓存 + JSON 全文日志。

本机无 MySQL/Redis/MongoDB 服务（见宪法 4.2），因此：
- MySQL  → sqlite3（结构化工单主数据，workorder_id 唯一键 + 幂等）
- Redis  → 进程内字典 + TTL 过期（派工队列 / 状态缓存）
- MongoDB→ JSONL 全文日志（按 workorder_id 可检索，状态变更逐条留痕）

所有降级在文档与产物中显式标注，不伪装为真实中间件。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from copy import deepcopy
from pathlib import Path

from schema import now_iso

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE.parent / "data"
ARTIFACTS = DATA_DIR / "artifacts"
DATA_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACTS.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "workorders.db"
LOG_PATH = DATA_DIR / "workorder_log.jsonl"

_lock = threading.RLock()
# Redis 降级：{key: (value, expire_at_monotonic)}
QUEUE: dict[str, tuple[object, float]] = {}
STATE_CACHE: dict[str, dict] = {}
ALERTS: list[dict] = []


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS workorders (
                workorder_id TEXT PRIMARY KEY,
                idempotency_key TEXT UNIQUE,
                device_id TEXT, site_id TEXT, fault_type TEXT, fault_code TEXT,
                status TEXT, assignee TEXT, estimated_hours REAL,
                created_at TEXT, created_by TEXT, payload TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS state_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workorder_id TEXT NOT NULL,
                from_status TEXT, to_status TEXT NOT NULL,
                operator TEXT NOT NULL, event TEXT NOT NULL,
                detail TEXT, changed_at TEXT NOT NULL
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_state_logs_wo ON state_logs(workorder_id)")
        c.commit()


init_db()


def _row_to_wo(row: tuple) -> dict:
    return json.loads(row[-1])


def insert_workorder(wo: dict) -> dict:
    """幂等写入：以 workorder_id 为唯一键，重试不重复建单。"""
    wid = wo["workorder_id"]
    idem = wo.get("idempotency_key")
    with _lock, sqlite3.connect(DB_PATH) as c:
        if idem:
            row = c.execute("SELECT payload FROM workorders WHERE idempotency_key=?", (idem,)).fetchone()
            if row:
                return {"created": False, "workorder": _row_to_wo(row), "reason": "IDEMPOTENT_HIT"}
        row = c.execute("SELECT payload FROM workorders WHERE workorder_id=?", (wid,)).fetchone()
        if row:
            return {"created": False, "workorder": _row_to_wo(row), "reason": "WORKORDER_ID_EXISTS"}
        est = wo.get("estimated_hours_and_level", {}).get("estimated_hours", 0)
        c.execute(
            """INSERT INTO workorders
               (workorder_id,idempotency_key,device_id,site_id,fault_type,fault_code,
                status,assignee,estimated_hours,created_at,created_by,payload)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (wid, idem, wo.get("device_id"), wo.get("site_id"), wo.get("fault_type"),
             wo.get("fault_code"), wo.get("status"), None, est, wo.get("created_at"),
             wo.get("created_by"), json.dumps(wo, ensure_ascii=False)),
        )
        c.commit()
    STATE_CACHE[wid] = {"status": wo["status"], "updated_at": now_iso()}
    return {"created": True, "workorder": deepcopy(wo), "reason": "CREATED"}


def update_workorder(wo: dict) -> dict:
    """覆盖更新主数据 payload（workorder_id 不变）。"""
    wid = wo["workorder_id"]
    with _lock, sqlite3.connect(DB_PATH) as c:
        cur = c.execute(
            """UPDATE workorders SET status=?, assignee=?, payload=? WHERE workorder_id=?""",
            (wo.get("status"), (wo.get("dispatch") or {}).get("assignee_id"),
             json.dumps(wo, ensure_ascii=False), wid),
        )
        c.commit()
        if cur.rowcount == 0:
            return {"ok": False, "reason": "NOT_FOUND"}
    STATE_CACHE[wid] = {"status": wo.get("status"), "updated_at": now_iso()}
    return {"ok": True, "workorder_id": wid}


def get_workorder(workorder_id: str) -> dict | None:
    with sqlite3.connect(DB_PATH) as c:
        row = c.execute("SELECT payload FROM workorders WHERE workorder_id=?", (workorder_id,)).fetchone()
    return _row_to_wo(row) if row else None


def list_workorders(limit: int = 200) -> list[dict]:
    with sqlite3.connect(DB_PATH) as c:
        rows = c.execute("SELECT payload FROM workorders ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [_row_to_wo(r) for r in rows]


def count_workorders() -> int:
    with sqlite3.connect(DB_PATH) as c:
        return int(c.execute("SELECT COUNT(*) FROM workorders").fetchone()[0])


def state_logs(workorder_id: str | None = None, limit: int = 200) -> list[dict]:
    with sqlite3.connect(DB_PATH) as c:
        if workorder_id:
            rows = c.execute(
                """SELECT workorder_id,from_status,to_status,operator,event,detail,changed_at
                   FROM state_logs WHERE workorder_id=? ORDER BY id LIMIT ?""",
                (workorder_id, limit),
            ).fetchall()
        else:
            rows = c.execute(
                """SELECT workorder_id,from_status,to_status,operator,event,detail,changed_at
                   FROM state_logs ORDER BY id DESC LIMIT ?""", (limit,),
            ).fetchall()
    keys = ("workorder_id", "from_status", "to_status", "operator", "event", "detail", "changed_at")
    return [dict(zip(keys, r)) for r in rows]


def log_state_change(
    workorder_id: str,
    from_status: str | None,
    to_status: str,
    operator: str,
    event: str = "STATE_CHANGE",
    detail: dict | None = None,
) -> dict:
    """状态变更记录前值/后值/操作人/时间：DB + JSONL 双写。"""
    rec = {
        "workorder_id": workorder_id,
        "from_status": from_status,
        "to_status": to_status,
        "operator": operator,
        "event": event,
        "detail": detail or {},
        "changed_at": now_iso(),
    }
    with _lock, sqlite3.connect(DB_PATH) as c:
        c.execute(
            """INSERT INTO state_logs
               (workorder_id,from_status,to_status,operator,event,detail,changed_at)
               VALUES (?,?,?,?,?,?,?)""",
            (workorder_id, from_status, to_status, operator, event,
             json.dumps(detail or {}, ensure_ascii=False), rec["changed_at"]),
        )
        c.commit()
        wo = get_workorder(workorder_id)
        if wo:
            wo.setdefault("timeline", []).append(rec)
            update_workorder(wo)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    STATE_CACHE[workorder_id] = {"status": to_status, "updated_at": rec["changed_at"]}
    return rec


def log_alert(kind: str, user: str, action: str, detail: dict | None = None) -> dict:
    """越权/未授权写操作告警，不静默丢弃。"""
    rec = {"kind": kind, "user": user, "action": action, "detail": detail or {},
           "at": now_iso(), "severity": "WARN"}
    with _lock:
        ALERTS.append(rec)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def alerts() -> list[dict]:
    return list(ALERTS)


# ---------- Redis 降级：TTL 队列 / 状态缓存 ----------

def queue_put(key: str, value: object, ttl: int = 300) -> dict:
    with _lock:
        QUEUE[key] = (deepcopy(value), time.monotonic() + ttl)
    return {"key": key, "ttl": ttl, "backend": "dict(TTL)-Redis降级"}


def queue_get(key: str):
    with _lock:
        item = QUEUE.get(key)
        if not item:
            return None
        value, expire = item
        if time.monotonic() > expire:
            QUEUE.pop(key, None)
            return None
        return deepcopy(value)


def queue_ttl_remaining(key: str) -> float | None:
    with _lock:
        item = QUEUE.get(key)
        return None if not item else round(item[1] - time.monotonic(), 3)


def cache_status(workorder_id: str) -> dict | None:
    return deepcopy(STATE_CACHE.get(workorder_id))
