"""
工单04 业务数据库访问层。

开发机/离线环境使用 SQLite（WAL + busy_timeout，支持多用户并发读）；
生产环境通过 AGENT_DB_PATH 指向挂载卷，或替换为 MySQL/PostgreSQL 适配层。
本模块只暴露参数化查询接口，禁止业务代码拼接 SQL，避免注入。
"""
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional

from app import config

_lock = threading.Lock()  # 建表与迁移串行化，避免多线程重复执行 DDL

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL, display_name TEXT NOT NULL, role TEXT NOT NULL,
    base TEXT NOT NULL, skills TEXT DEFAULT '', active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS token_blacklist(
    jti TEXT PRIMARY KEY, username TEXT NOT NULL, revoked_at TEXT NOT NULL,
    expires_at TEXT NOT NULL, reason TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS devices(
    device_no TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT, base TEXT,
    site TEXT, line TEXT, location TEXT, rated_params TEXT, status TEXT,
    protocol TEXT, points_json TEXT, fault_codes TEXT
);
CREATE TABLE IF NOT EXISTS work_orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT, work_order_no TEXT UNIQUE NOT NULL,
    device_no TEXT NOT NULL, base TEXT NOT NULL, fault_code TEXT,
    fault_class TEXT, priority TEXT, status TEXT, assignee TEXT, creator TEXT,
    safety_notice TEXT, payload_json TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS work_order_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, work_order_no TEXT NOT NULL,
    event_id TEXT UNIQUE NOT NULL, event_type TEXT NOT NULL, source TEXT,
    payload_json TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS diagnoses(
    id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT NOT NULL, username TEXT,
    question TEXT, device_no TEXT, fault_code TEXT, confidence REAL,
    route TEXT, output_json TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS spare_parts(
    part_no TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT, brand TEXT,
    unit TEXT, stock INTEGER, safety_stock INTEGER, lead_days INTEGER,
    abc TEXT, supplier TEXT
);
CREATE TABLE IF NOT EXISTS audit_logs(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, username TEXT,
    role TEXT, base TEXT, action TEXT, method TEXT, path TEXT,
    status_code INTEGER, detail TEXT
);
CREATE TABLE IF NOT EXISTS cost_records(
    id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT, model TEXT,
    route TEXT, tokens_in INTEGER, tokens_out INTEGER, cost REAL,
    cached INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS cache_entries(
    key TEXT PRIMARY KEY, value_json TEXT NOT NULL, created_at REAL NOT NULL,
    expires_at REAL NOT NULL, hits INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS uploads(
    id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, kind TEXT,
    device_no TEXT, username TEXT, path TEXT, note TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_wo_device ON work_orders(device_no);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_logs(ts);
CREATE INDEX IF NOT EXISTS idx_cost_trace ON cost_records(trace_id);
"""


def _connect() -> sqlite3.Connection:
    """创建连接：行工厂为 dict，开启 WAL 与外键。"""
    conn = sqlite3.connect(str(config.DB_PATH), timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_conn():
    """上下文管理连接，异常回滚，正常提交。"""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """初始化表结构（幂等）。"""
    with _lock, get_conn() as conn:
        conn.executescript(SCHEMA)


def query(sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    """查询多行，返回 dict 列表。"""
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]


def query_one(sql: str, params: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
    """查询单行，无结果返回 None。"""
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    """执行写操作，返回 lastrowid。"""
    with get_conn() as conn:
        cur = conn.execute(sql, tuple(params))
        return int(cur.lastrowid or 0)


def execute_rowcount(sql: str, params: Iterable[Any] = ()) -> int:
    """执行写操作，返回受影响行数（用于审计与幂等判断）。"""
    with get_conn() as conn:
        cur = conn.execute(sql, tuple(params))
        return int(cur.rowcount)


def executemany(sql: str, seq: Iterable[Iterable[Any]]) -> None:
    """批量写入，用于种子数据与备份恢复。"""
    with get_conn() as conn:
        conn.executemany(sql, [tuple(x) for x in seq])


def table_counts() -> Dict[str, int]:
    """统计核心表行数，供监控面板与验收脚本使用。"""
    names = ["users", "devices", "work_orders", "diagnoses", "spare_parts", "audit_logs"]
    out: Dict[str, int] = {}
    for name in names:
        row = query_one(f"SELECT COUNT(1) AS c FROM {name}")  # 表名为白名单常量
        out[name] = int(row["c"]) if row else 0
    return out
