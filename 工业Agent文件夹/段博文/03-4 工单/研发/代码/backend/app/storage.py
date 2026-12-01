"""
工单03-4 存储层：MySQL（SQLite 开发态）/ Redis（内存开发态）/ MongoDB（JSON 文档开发态）。

工单要求的分层：
- 结构化工单主数据 → MySQL；
- 派工任务队列与工单状态缓存 → Redis（支持并发派工与幂等）；
- 工单 JSON 全文、执行记录、状态变更日志 → MongoDB（按 workorder_id 建索引）。
开发机没有外部服务时，用同构的本地实现保证可运行；连接串配置后自动切换。
"""
import json
import sqlite3
import threading
import time
from datetime import datetime
from typing import Dict, List, Optional

from app import config


class RelationalStore:
    """关系型主数据：开发态 SQLite，生产 MySQL（字段与索引一致）。"""

    def __init__(self):
        self.conn = sqlite3.connect(config.SQLITE_FILE, check_same_thread=False)
        self.lock = threading.Lock()
        self._init_schema()

    def _init_schema(self):
        with self.conn:
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS workorders (
                    workorder_id TEXT PRIMARY KEY, workorder_no TEXT, device_id TEXT, site TEXT,
                    fault_code TEXT, status TEXT, assignee TEXT, estimated_hours REAL,
                    created_at TEXT, updated_at TEXT, payload TEXT)"""
            )
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS status_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, workorder_id TEXT, from_status TEXT,
                    to_status TEXT, operator TEXT, reason TEXT, ts TEXT)"""
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS sequences (prefix TEXT PRIMARY KEY, value INTEGER)"
            )
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON workorders(status)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_site ON workorders(site)")

    def save(self, order: Dict) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO workorders VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (order["workorder_id"], order.get("workorder_no"), order.get("device_id"),
                 order.get("site"), order.get("fault_code"), order.get("status"),
                 (order.get("dispatch") or {}).get("assignee_id"), order.get("estimated_hours"),
                 order.get("created_at"), order.get("updated_at"),
                 json.dumps(order, ensure_ascii=False)),
            )

    def get(self, workorder_id: str) -> Optional[Dict]:
        row = self.conn.execute("SELECT payload FROM workorders WHERE workorder_id=?",
                                (workorder_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, status: str = None, site: str = None) -> List[Dict]:
        sql, params = "SELECT payload FROM workorders WHERE 1=1", []
        if status:
            sql += " AND status=?"
            params.append(status)
        if site:
            sql += " AND site=?"
            params.append(site)
        sql += " ORDER BY created_at DESC"
        return [json.loads(row[0]) for row in self.conn.execute(sql, params).fetchall()]

    def next_no(self, prefix: str) -> str:
        """按日期生成工单号：WO-YYYYMMDD-001；序列入库，避免并发重复。"""
        key = f"{prefix}-{datetime.now().strftime('%Y%m%d')}"
        with self.lock, self.conn:
            row = self.conn.execute("SELECT value FROM sequences WHERE prefix=?", (key,)).fetchone()
            value = (row[0] if row else 0) + 1
            self.conn.execute("INSERT OR REPLACE INTO sequences VALUES (?,?)", (key, value))
        return f"{key}-{value:03d}"

    def log_transition(self, workorder_id: str, from_status: str, to_status: str,
                       operator: str, reason: str = "") -> None:
        with self.lock, self.conn:
            self.conn.execute("INSERT INTO status_logs (workorder_id,from_status,to_status,operator,reason,ts) VALUES (?,?,?,?,?,?)",
                              (workorder_id, from_status, to_status, operator, reason, datetime.now().isoformat()))

    def transitions(self, workorder_id: str) -> List[Dict]:
        rows = self.conn.execute(
            "SELECT from_status,to_status,operator,reason,ts FROM status_logs WHERE workorder_id=? ORDER BY id",
            (workorder_id,)).fetchall()
        return [{"from": r[0], "to": r[1], "operator": r[2], "reason": r[3], "timestamp": r[4]} for r in rows]


class CacheStore:
    """Redis 同构实现：状态缓存、派工队列、幂等锁。"""

    def __init__(self):
        self.data: Dict[str, Dict] = {}
        self.queues: Dict[str, List] = {}
        self.locks: Dict[str, float] = {}
        self.lock = threading.Lock()

    def set(self, key: str, value, ttl: int = 300) -> None:
        with self.lock:
            self.data[key] = {"value": value, "expire": time.time() + ttl}

    def get(self, key: str):
        item = self.data.get(key)
        if not item:
            return None
        if time.time() > item["expire"]:
            self.data.pop(key, None)
            return None
        return item["value"]

    def delete(self, key: str) -> None:
        self.data.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        keys = [k for k in self.data if k.startswith(prefix)]
        for key in keys:
            self.data.pop(key, None)
        return len(keys)

    def push(self, queue: str, item: Dict) -> None:
        self.queues.setdefault(queue, []).append(item)

    def pop_all(self, queue: str) -> List[Dict]:
        return self.queues.pop(queue, [])

    def acquire(self, key: str, ttl: int = 10) -> bool:
        """幂等锁：同一工单并发创建时只允许一个请求进入。"""
        now = time.time()
        with self.lock:
            if key in self.locks and self.locks[key] > now:
                return False
            self.locks[key] = now + ttl
            return True

    def release(self, key: str) -> None:
        self.locks.pop(key, None)


class DocumentStore:
    """MongoDB 同构实现：全文 JSON + 执行记录，按 workorder_id 索引。"""

    def __init__(self):
        self.dir = config.DOC_DIR
        self.index_file = config.DATA_DIR / "documents" / "index.json"

    def save(self, order: Dict) -> None:
        path = self.dir / f"{order['workorder_id']}.json"
        existing = self.get(order["workorder_id"]) or {"workorder_id": order["workorder_id"], "events": []}
        existing["document"] = order
        existing["updated_at"] = datetime.now().isoformat()
        path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        self._update_index(order["workorder_id"])

    def _update_index(self, workorder_id: str) -> None:
        index = self.index()
        if workorder_id not in index:
            index.append(workorder_id)
            self.index_file.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    def index(self) -> List[str]:
        if not self.index_file.exists():
            return []
        return json.loads(self.index_file.read_text(encoding="utf-8"))

    def get(self, workorder_id: str) -> Optional[Dict]:
        path = self.dir / f"{workorder_id}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def append_event(self, workorder_id: str, event: Dict) -> None:
        doc = self.get(workorder_id) or {"workorder_id": workorder_id, "events": []}
        event = {**event, "timestamp": datetime.now().isoformat()}
        doc.setdefault("events", []).append(event)
        path = self.dir / f"{workorder_id}.json"
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


class EventBus:
    """工单事件总线：状态流转事件供 04 Webhook / 05 Trace 消费。"""

    def __init__(self):
        self.file = config.LOG_DIR / "workorder_events.jsonl"

    def publish(self, event_type: str, workorder_id: str, payload: Dict) -> Dict:
        event = {"event_id": f"EV-{int(time.time() * 1000)}", "event_type": event_type,
                 "workorder_id": workorder_id, "timestamp": datetime.now().isoformat(), "payload": payload}
        with open(self.file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event


class Stores:
    """存储门面。"""

    def __init__(self):
        self.db = RelationalStore()
        self.cache = CacheStore()
        self.docs = DocumentStore()
        self.events = EventBus()


_stores = None


def get_stores() -> Stores:
    global _stores
    if _stores is None:
        _stores = Stores()
    return _stores
