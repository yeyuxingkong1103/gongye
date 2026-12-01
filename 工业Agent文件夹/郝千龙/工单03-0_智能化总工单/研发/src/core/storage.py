# -*- coding: utf-8 -*-
"""分层存储访问层（本地可运行版）。

生产架构要求：MySQL（主数据）+ MongoDB（文档/日志）+ Redis（热缓存）。
本课程交付环境未启动上述中间件，因此提供**同构的本地降级实现**，接口保持一致：

    MySQL      -> SQLite       (关系表、唯一键、事务)
    MongoDB    -> JSONL/JSON   (按 doc_id / workorder_id 索引的文件集合)
    Redis      -> TTLCache     (进程内 TTL 缓存；可无缝替换为 redis.Redis)

所有实现均标注 ``backend``，检索与诊断结果会如实记录实际后端，避免把降级实现
冒充成生产中间件（对应工单"不得伪造数据/环境"的验收要求）。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


class SQLiteStore:
    """关系型存储（MySQL 降级实现）。

    当前建有两张表：
    * ``asset_registry``：文档资产台账，唯一键 asset_id / sha256；
    * ``workorder_master``：工单主数据，唯一键 workorder_id（幂等建单）。
    """

    def __init__(self, db_path: str | Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.backend = "sqlite(mysql-compatible)"
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS asset_registry (
                    asset_id      TEXT PRIMARY KEY,
                    file_name     TEXT NOT NULL,
                    rel_path      TEXT NOT NULL,
                    category      TEXT,
                    file_type     TEXT,
                    size_bytes    INTEGER,
                    sha256        TEXT UNIQUE,
                    commit_sha    TEXT,
                    page_count    INTEGER DEFAULT 0,
                    parse_status  TEXT,
                    parser        TEXT,
                    created_at    TEXT
                );
                CREATE TABLE IF NOT EXISTS workorder_master (
                    workorder_id   TEXT PRIMARY KEY,
                    device_id      TEXT,
                    site_id        TEXT,
                    fault_type     TEXT,
                    fault_code     TEXT,
                    status         TEXT,
                    assignee       TEXT,
                    confidence     REAL,
                    estimated_hours REAL,
                    urgency_level  TEXT,
                    created_at     TEXT,
                    updated_at     TEXT
                );
                CREATE TABLE IF NOT EXISTS workorder_events (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    workorder_id  TEXT,
                    from_status   TEXT,
                    to_status     TEXT,
                    operator      TEXT,
                    reason        TEXT,
                    created_at    TEXT
                );
                """
            )

    # ------------------------- 资产台账 -------------------------
    def upsert_asset(self, row: Dict[str, Any]) -> None:
        """按 asset_id 幂等写入资产台账。"""
        cols = ["asset_id", "file_name", "rel_path", "category", "file_type", "size_bytes",
                "sha256", "commit_sha", "page_count", "parse_status", "parser", "created_at"]
        values = [row.get(c) for c in cols]
        with self._lock, self._connect() as conn:
            conn.execute(
                f"INSERT INTO asset_registry ({','.join(cols)}) VALUES ({','.join(['?']*len(cols))}) "
                f"ON CONFLICT(asset_id) DO UPDATE SET "
                f"{','.join(f'{c}=excluded.{c}' for c in cols[1:])}",
                values,
            )

    def list_assets(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM asset_registry ORDER BY asset_id").fetchall()
        return [dict(r) for r in rows]

    # ------------------------- 工单主数据 -------------------------
    def insert_workorder(self, row: Dict[str, Any]) -> bool:
        """插入工单；若 workorder_id 已存在则返回 False（幂等）。"""
        cols = ["workorder_id", "device_id", "site_id", "fault_type", "fault_code", "status",
                "assignee", "confidence", "estimated_hours", "urgency_level", "created_at", "updated_at"]
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                f"INSERT OR IGNORE INTO workorder_master ({','.join(cols)}) "
                f"VALUES ({','.join(['?']*len(cols))})",
                [row.get(c) for c in cols],
            )
            return cur.rowcount > 0

    def update_workorder_status(self, workorder_id: str, status: str, assignee: str | None,
                                operator: str, reason: str, ts: str) -> bool:
        """更新工单状态并写入状态变更日志（变更前/后值、操作人、时间）。"""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT status FROM workorder_master WHERE workorder_id=?",
                               (workorder_id,)).fetchone()
            if not row:
                return False
            old = row["status"]
            conn.execute(
                "UPDATE workorder_master SET status=?, assignee=COALESCE(?, assignee), updated_at=? "
                "WHERE workorder_id=?",
                (status, assignee, ts, workorder_id),
            )
            conn.execute(
                "INSERT INTO workorder_events (workorder_id,from_status,to_status,operator,reason,created_at) "
                "VALUES (?,?,?,?,?,?)",
                (workorder_id, old, status, operator, reason, ts),
            )
            return True

    def get_workorder(self, workorder_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM workorder_master WHERE workorder_id=?",
                               (workorder_id,)).fetchone()
        return dict(row) if row else None


class JSONDocStore:
    """文档型存储（MongoDB 降级实现）：一个集合 = 一个 JSONL 文件。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.backend = "jsonl(mongodb-compatible)"
        self._lock = threading.Lock()

    def _file(self, collection: str) -> Path:
        return self.root / f"{collection}.jsonl"

    def insert(self, collection: str, doc: Dict[str, Any]) -> None:
        with self._lock, self._file(collection).open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(doc, ensure_ascii=False) + "\n")

    def insert_many(self, collection: str, docs: Iterable[Dict[str, Any]]) -> None:
        with self._lock, self._file(collection).open("a", encoding="utf-8") as fp:
            for doc in docs:
                fp.write(json.dumps(doc, ensure_ascii=False) + "\n")

    def find(self, collection: str, predicate=None, limit: int = 0) -> List[Dict[str, Any]]:
        path = self._file(collection)
        if not path.exists():
            return []
        out: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as fp:
            for line in fp:
                line = line.strip()
                if not line:
                    continue
                try:
                    doc = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if predicate is None or predicate(doc):
                    out.append(doc)
                    if limit and len(out) >= limit:
                        break
        return out

    def find_one(self, collection: str, predicate) -> Optional[Dict[str, Any]]:
        items = self.find(collection, predicate, limit=1)
        return items[0] if items else None

    def save_single(self, name: str, doc: Dict[str, Any]) -> None:
        """保存单文档 JSON（用于索引清单、快照等）。"""
        path = self.root / f"{name}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def load_single(self, name: str) -> Optional[Dict[str, Any]]:
        path = self.root / f"{name}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))


class TTLCache:
    """带 TTL 的缓存（Redis 降级实现），线程安全，支持按配置版本自动失效。"""

    def __init__(self, ttl_seconds: int = 600, version: str = "v1") -> None:
        self.ttl = ttl_seconds
        self.version = version
        self.backend = "memory(redis-compatible)"
        self._data: Dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def _key(self, key: str) -> str:
        return f"{self.version}:{key}"

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            item = self._data.get(self._key(key))
            if not item:
                self.misses += 1
                return None
            expire_at, value = item
            if expire_at < time.time():
                self._data.pop(self._key(key), None)
                self.misses += 1
                return None
            self.hits += 1
            return value

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        with self._lock:
            self._data[self._key(key)] = (time.time() + (ttl or self.ttl), value)

    def clear(self) -> None:
        """清空缓存（评测对照或配置热更新时调用）。"""
        with self._lock:
            self._data.clear()

    def stats(self) -> Dict[str, Any]:
        total = self.hits + self.misses
        return {
            "backend": self.backend,
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
            "size": len(self._data),
            "version": self.version,
        }
