# -*- coding: utf-8 -*-
"""
存储抽象模块
------------
按工单要求实现"分层存储"：结构化主数据（SQLite 模拟 MySQL）、文档型明细（JSON 文件模拟
MongoDB）、热数据缓存（Redis / 本地 TTL 缓存）。生产环境只需把 `storage_mode` 切到
production，并替换对应连接串即可复用同一套业务代码。

包含三类组件：
- SqliteMainStore   : 资产台账、工单主数据、审批与状态日志（关系型）
- JsonDocumentStore : 解析 JSON、诊断全文、Trace、Badcase（文档型，按 collection 分目录）
- HybridCache       : 优先 Redis，连接失败自动降级为进程内 TTL 缓存，带命中率统计
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.core.config import get_settings


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
class JsonLite:
    """轻量 JSON 文件读写工具（原子写入，避免并发写坏文件）。"""

    _locks: Dict[str, threading.Lock] = {}
    _guard = threading.Lock()

    @classmethod
    def _lock_for(cls, path: Path) -> threading.Lock:
        key = str(path)
        with cls._guard:
            if key not in cls._locks:
                cls._locks[key] = threading.Lock()
            return cls._locks[key]

    @classmethod
    def read(cls, path: Path, default: Any = None) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return default

    @classmethod
    def write(cls, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = cls._lock_for(path)
        with lock:
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)

    @classmethod
    def append_jsonl(cls, path: Path, row: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = cls._lock_for(path)
        with lock:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    @classmethod
    def read_jsonl(cls, path: Path) -> List[Dict[str, Any]]:
        if not path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows

    @classmethod
    def overwrite_jsonl(cls, path: Path, rows: Iterable[Dict[str, Any]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = cls._lock_for(path)
        with lock:
            tmp = path.with_suffix(path.suffix + ".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            tmp.replace(path)


# ---------------------------------------------------------------------------
# 关系型主数据（SQLite 模拟 MySQL，生产可直接替换为 MySQL 驱动）
# ---------------------------------------------------------------------------
class SqliteMainStore:
    """结构化主数据存储：资产台账、工单主表、状态流转、审批记录、评测批次。"""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS asset_ledger (
        asset_id TEXT PRIMARY KEY,
        file_name TEXT NOT NULL,
        file_format TEXT,
        size_bytes INTEGER,
        category TEXT,
        page_count INTEGER,
        source_path TEXT,
        commit_sha TEXT,
        source_hash TEXT,
        parsed_at TEXT,
        status TEXT
    );
    CREATE TABLE IF NOT EXISTS workorder_main (
        workorder_id TEXT PRIMARY KEY,
        device_id TEXT,
        site_id TEXT,
        fault_type TEXT,
        fault_code TEXT,
        status TEXT,
        assignee TEXT,
        estimated_hours REAL,
        urgency_level TEXT,
        confidence REAL,
        created_at TEXT,
        updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS workorder_status_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        workorder_id TEXT,
        from_status TEXT,
        to_status TEXT,
        operator TEXT,
        role TEXT,
        reason TEXT,
        created_at TEXT
    );
    CREATE TABLE IF NOT EXISTS eval_run (
        run_id TEXT PRIMARY KEY,
        dataset TEXT,
        config_version TEXT,
        commit_sha TEXT,
        hit3 REAL,
        context_recall REAL,
        faithfulness REAL,
        answer_relevance REAL,
        task_success REAL,
        gate_result TEXT,
        created_at TEXT
    );
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        settings = get_settings()
        self.db_path = db_path or (settings.runtime_dir / "index" / "main.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(self.SCHEMA)
            conn.commit()

    def execute(self, sql: str, params: Tuple[Any, ...] = ()) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(sql, params)
            conn.commit()

    def executemany(self, sql: str, rows: List[Tuple[Any, ...]]) -> None:
        if not rows:
            return
        with self._lock, self._connect() as conn:
            conn.executemany(sql, rows)
            conn.commit()

    def query(self, sql: str, params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            cur = conn.execute(sql, params)
            return [dict(row) for row in cur.fetchall()]

    def upsert_asset(self, row: Dict[str, Any]) -> None:
        self.execute(
            """INSERT INTO asset_ledger
               (asset_id,file_name,file_format,size_bytes,category,page_count,source_path,
                commit_sha,source_hash,parsed_at,status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(asset_id) DO UPDATE SET
                 file_name=excluded.file_name, size_bytes=excluded.size_bytes,
                 category=excluded.category, page_count=excluded.page_count,
                 parsed_at=excluded.parsed_at, status=excluded.status""",
            (row["asset_id"], row["file_name"], row.get("file_format"), row.get("size_bytes", 0),
             row.get("category"), row.get("page_count", 0), row.get("source_path"),
             row.get("commit_sha"), row.get("source_hash"), row.get("parsed_at"), row.get("status")),
        )

    def upsert_workorder(self, row: Dict[str, Any]) -> None:
        """以工单号为唯一键幂等写入，重复调用不会产生重复工单。"""
        self.execute(
            """INSERT INTO workorder_main
               (workorder_id,device_id,site_id,fault_type,fault_code,status,assignee,
                estimated_hours,urgency_level,confidence,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(workorder_id) DO UPDATE SET
                 status=excluded.status, assignee=excluded.assignee,
                 updated_at=excluded.updated_at""",
            (row["workorder_id"], row.get("device_id"), row.get("site_id"), row.get("fault_type"),
             row.get("fault_code"), row.get("status"), row.get("assignee"),
             row.get("estimated_hours", 0), row.get("urgency_level"),
             row.get("confidence", 0), row.get("created_at"), row.get("updated_at")),
        )

    def log_status(self, workorder_id: str, from_status: str, to_status: str,
                   operator: str, role: str, reason: str, created_at: str) -> None:
        self.execute(
            """INSERT INTO workorder_status_log
               (workorder_id,from_status,to_status,operator,role,reason,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (workorder_id, from_status, to_status, operator, role, reason, created_at),
        )

    def list_workorders(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self.query(
            "SELECT * FROM workorder_main ORDER BY updated_at DESC LIMIT ?", (limit,)
        )

    def save_eval_run(self, row: Dict[str, Any]) -> None:
        self.execute(
            """INSERT OR REPLACE INTO eval_run
               (run_id,dataset,config_version,commit_sha,hit3,context_recall,faithfulness,
                answer_relevance,task_success,gate_result,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (row["run_id"], row["dataset"], row["config_version"], row["commit_sha"],
             row.get("hit3", 0), row.get("context_recall", 0), row.get("faithfulness", 0),
             row.get("answer_relevance", 0), row.get("task_success", 0),
             row.get("gate_result", "PENDING"), row.get("created_at")),
        )


# ---------------------------------------------------------------------------
# 文档型存储（JSON 目录模拟 MongoDB）
# ---------------------------------------------------------------------------
class JsonDocumentStore:
    """按 collection 组织的文档存储，每条文档自动补充 _id 与时间戳。"""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = root or (get_settings().runtime_dir / "documents")
        self.root.mkdir(parents=True, exist_ok=True)

    def _coll_path(self, collection: str) -> Path:
        safe = "".join(ch for ch in collection if ch.isalnum() or ch in "_-")
        return self.root / f"{safe}.jsonl"

    def insert(self, collection: str, doc: Dict[str, Any]) -> str:
        doc = dict(doc)
        doc.setdefault("_id", f"{collection}-{int(time.time() * 1000)}-{id(doc) % 10000}")
        doc.setdefault("_created_at", time.strftime("%Y-%m-%d %H:%M:%S"))
        JsonLite.append_jsonl(self._coll_path(collection), doc)
        return str(doc["_id"])

    def bulk_insert(self, collection: str, docs: List[Dict[str, Any]]) -> int:
        path = self._coll_path(collection)
        existing = JsonLite.read_jsonl(path)
        for doc in docs:
            doc = dict(doc)
            doc.setdefault("_id", f"{collection}-{len(existing) + 1}")
            doc.setdefault("_created_at", time.strftime("%Y-%m-%d %H:%M:%S"))
            existing.append(doc)
        JsonLite.overwrite_jsonl(path, existing)
        return len(docs)

    def find(self, collection: str, limit: int = 200, **filters: Any) -> List[Dict[str, Any]]:
        rows = JsonLite.read_jsonl(self._coll_path(collection))
        result = []
        for row in rows:
            if all(row.get(k) == v for k, v in filters.items()):
                result.append(row)
        return result[-limit:]

    def replace_all(self, collection: str, docs: List[Dict[str, Any]]) -> None:
        JsonLite.overwrite_jsonl(self._coll_path(collection), docs)

    def count(self, collection: str) -> int:
        return len(JsonLite.read_jsonl(self._coll_path(collection)))


# ---------------------------------------------------------------------------
# 缓存（Redis 优先，自动降级本地 TTL）
# ---------------------------------------------------------------------------
@dataclass
class CacheStats:
    hit: int = 0
    miss: int = 0
    saved_tokens: int = 0
    backend: str = "local"

    def hit_rate(self) -> float:
        total = self.hit + self.miss
        return round(self.hit / total, 4) if total else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {"hit": self.hit, "miss": self.miss, "hit_rate": self.hit_rate(),
                "saved_tokens": self.saved_tokens, "backend": self.backend}


class HybridCache:
    """统一缓存门面：优先 Redis，不可用时自动降级，业务无感知。"""

    def __init__(self, namespace: str = "agent") -> None:
        settings = get_settings()
        self.namespace = namespace
        self.stats = CacheStats()
        self._local: Dict[str, Tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._redis = None
        self._redis_ttl = settings.cache_ttl
        if settings.storage_mode == "production":
            try:  # pragma: no cover - 生产路径依赖真实 Redis
                import redis  # type: ignore

                client = redis.Redis.from_url(settings.redis_url, socket_timeout=1.5,
                                              decode_responses=True)
                client.ping()
                self._redis = client
                self.stats.backend = "redis"
            except Exception:
                self._redis = None

    def _key(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    def get(self, key: str) -> Optional[Any]:
        full = self._key(key)
        if self._redis is not None:
            try:
                raw = self._redis.get(full)
                if raw is not None:
                    self.stats.hit += 1
                    return json.loads(raw)
            except Exception:
                pass
        with self._lock:
            item = self._local.get(full)
            if item and item[0] > time.time():
                self.stats.hit += 1
                return item[1]
            if item:
                self._local.pop(full, None)
        self.stats.miss += 1
        return None

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        ttl = ttl or self._redis_ttl
        full = self._key(key)
        payload = json.dumps(value, ensure_ascii=False)
        if self._redis is not None:
            try:
                self._redis.setex(full, ttl, payload)
                return
            except Exception:
                pass
        with self._lock:
            self._local[full] = (time.time() + ttl, value)

    def invalidate_prefix(self, prefix: str) -> int:
        """配置版本升级时批量失效旧缓存。"""
        count = 0
        full_prefix = self._key(prefix)
        with self._lock:
            for key in list(self._local.keys()):
                if key.startswith(full_prefix):
                    self._local.pop(key, None)
                    count += 1
        if self._redis is not None:
            try:
                for key in self._redis.scan_iter(match=f"{full_prefix}*"):
                    self._redis.delete(key)
                    count += 1
            except Exception:
                pass
        return count

    def snapshot(self) -> Dict[str, Any]:
        return self.stats.to_dict()

    def clear(self) -> int:
        """清空本地缓存（评测冷启动对比用）。"""
        with self._lock:
            count = len(self._local)
            self._local.clear()
        self.stats = CacheStats(backend=self.stats.backend)
        return count


# ---------------------------------------------------------------------------
# 快照管理：知识库 / 图谱版本与回滚
# ---------------------------------------------------------------------------
class SnapshotManager:
    """为知识库与图谱提供版本快照，支持回滚（工单03-4 数据飞轮要求）。"""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = root or get_settings().snapshot_dir
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"

    def create(self, name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        version = f"{name}-{time.strftime('%Y%m%d%H%M%S')}"
        target = self.root / f"{version}.json"
        JsonLite.write(target, payload)
        manifest = JsonLite.read(self.manifest_path, {"snapshots": []})
        manifest["snapshots"].append({
            "version": version, "path": str(target),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "commit_sha": get_settings().commit_sha,
            "size_bytes": target.stat().st_size,
        })
        JsonLite.write(self.manifest_path, manifest)
        return {"version": version, "path": str(target)}

    def list(self) -> List[Dict[str, Any]]:
        return JsonLite.read(self.manifest_path, {"snapshots": []}).get("snapshots", [])

    def load(self, version: str) -> Optional[Dict[str, Any]]:
        for item in self.list():
            if item["version"] == version:
                return JsonLite.read(Path(item["path"]))
        return None
