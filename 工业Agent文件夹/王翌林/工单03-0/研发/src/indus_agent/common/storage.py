# -*- coding: utf-8 -*-
"""持久化适配层。

工单要求 MySQL（结构化主数据）/ MongoDB（全文与日志）/ Redis（缓存与队列）。
教学环境未安装上述服务，此处提供**同名语义的本地适配器**：
  * SqliteDB   —— 替代 MySQL，表结构一致，可平滑迁移；
  * DocStore   —— 替代 MongoDB，按集合/ID 落 JSON 文件并建索引；
  * TTLCache   —— 替代 Redis 的 GET/SET/TTL/命中统计；
  * AuditLog   —— 追加式审计日志。
运行时会在 storage_meta.json 中标注 backend=sqlite/file，绝不伪装成真实服务。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import CONFIG


def json_read(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def json_write(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class SqliteDB:
    """MySQL 语义的结构化存储（本地 SQLite 适配器）。"""

    DDL = [
        """CREATE TABLE IF NOT EXISTS documents (
            doc_id TEXT PRIMARY KEY, path TEXT, category TEXT, fmt TEXT, size INTEGER,
            sha256 TEXT, pages INTEGER, chunks INTEGER, commit_sha TEXT,
            parsed_at TEXT, meta_json TEXT)""",
        """CREATE TABLE IF NOT EXISTS workorders (
            workorder_id TEXT PRIMARY KEY, site_id TEXT, device_id TEXT, fault_code TEXT,
            status TEXT, confidence REAL, assigned_to TEXT, revision INTEGER,
            created_at TEXT, updated_at TEXT, payload_json TEXT)""",
        """CREATE TABLE IF NOT EXISTS workorder_status (
            id INTEGER PRIMARY KEY AUTOINCREMENT, workorder_id TEXT, from_status TEXT,
            to_status TEXT, operator TEXT, role TEXT, reason TEXT, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS knowledge_versions (
            version TEXT PRIMARY KEY, commit_sha TEXT, snapshot_path TEXT, status TEXT,
            metrics_json TEXT, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS tool_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT, trace_id TEXT, tool TEXT,
            params_json TEXT, result_status TEXT, requires_approval INTEGER,
            approved_by TEXT, created_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS expert_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT, workorder_id TEXT, reviewer TEXT,
            decision TEXT, comment TEXT, created_at TEXT)""",
    ]

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or (CONFIG.STORE_DIR / "indus.db"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            for ddl in self.DDL:
                self._conn.execute(ddl)
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(workorders)").fetchall()}
            if "fault_code" not in cols:
                self._conn.execute("ALTER TABLE workorders ADD COLUMN fault_code TEXT")
            self._conn.commit()

    def execute(self, sql: str, params: tuple = ()) -> None:
        with self._lock:
            self._conn.execute(sql, params)
            self._conn.commit()

    def query(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def upsert(self, table: str, row: Dict[str, Any], pk: str = "id") -> None:
        """按主键幂等写入：存在则更新，不存在则插入。"""
        cols = list(row.keys())
        placeholders = ",".join("?" for _ in cols)
        updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != pk)
        sql = (f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders}) "
               f"ON CONFLICT({pk}) DO UPDATE SET {updates}")
        self.execute(sql, tuple(row[c] for c in cols))

    def count(self, table: str) -> int:
        rows = self.query(f"SELECT COUNT(*) AS c FROM {table}")
        return int(rows[0]["c"]) if rows else 0

    def close(self) -> None:
        self._conn.close()


class DocStore:
    """MongoDB 语义的文档存储（按集合落 JSON 文件，附内存索引）。"""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = Path(root or (CONFIG.STORE_DIR / "docs"))
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, collection: str, doc_id: str) -> Path:
        safe = doc_id.replace("/", "_").replace("\\", "_")
        return self.root / collection / f"{safe}.json"

    def put(self, collection: str, doc_id: str, doc: Dict[str, Any]) -> None:
        doc = dict(doc)
        doc.setdefault("_id", doc_id)
        json_write(self._p(collection, doc_id), doc)

    def get(self, collection: str, doc_id: str) -> Optional[Dict[str, Any]]:
        return json_read(self._p(collection, doc_id))

    def list(self, collection: str, limit: int = 1000) -> List[Dict[str, Any]]:
        folder = self.root / collection
        if not folder.exists():
            return []
        out: List[Dict[str, Any]] = []
        for f in sorted(folder.glob("*.json"))[:limit]:
            data = json_read(f)
            if isinstance(data, dict):
                out.append(data)
        return out

    def count(self, collection: str) -> int:
        folder = self.root / collection
        return len(list(folder.glob("*.json"))) if folder.exists() else 0


class TTLCache:
    """Redis 语义的 TTL 缓存，带命中率统计与配置版本失效。"""

    def __init__(self, ttl_s: int = CONFIG.CACHE_TTL_S) -> None:
        self.ttl_s = ttl_s
        self._data: Dict[str, tuple] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.saved_tokens = 0

    def _key(self, key: str, version: str = "") -> str:
        return f"{version}::{key}"

    def get(self, key: str, version: str = "") -> Optional[Any]:
        k = self._key(key, version)
        with self._lock:
            item = self._data.get(k)
            if item and item[1] > time.time():
                self.hits += 1
                return item[0]
            if item:
                self._data.pop(k, None)
            self.misses += 1
            return None

    def set(self, key: str, value: Any, version: str = "", saved_tokens: int = 0) -> None:
        with self._lock:
            self._data[self._key(key, version)] = (value, time.time() + self.ttl_s)
            self.saved_tokens += saved_tokens

    def invalidate_version(self, version: str) -> int:
        """配置版本升级时让旧缓存自动失效。"""
        with self._lock:
            stale = [k for k in self._data if k.startswith(f"{version}::")]
            for k in stale:
                self._data.pop(k, None)
        return len(stale)

    def stats(self) -> Dict[str, float]:
        total = self.hits + self.misses
        return {
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
            "saved_tokens": self.saved_tokens,
            "entries": len(self._data),
        }


class AuditLog:
    """追加式审计日志（工具调用、越权、审批全留痕）。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or (CONFIG.STORE_DIR / "audit.jsonl"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def append(self, event: Dict[str, Any]) -> None:
        event = dict(event)
        event.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").strip().splitlines()
        return [json.loads(x) for x in lines[-limit:] if x.strip()]
