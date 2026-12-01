# -*- coding: utf-8 -*-
"""存储适配层：Redis（短期）/ MongoDB（情景）/ MySQL（长期元数据）。

本机未部署时使用同语义降级实现，并在返回 meta 中标注 backend：
- Redis   -> 进程内 TTL 字典（key 过期、stats 可查）
- MongoDB -> 本地 JSONL 集合（支持 filter / 去重 / 归档）
- MySQL   -> SQLite 文件（相同表结构与 SQL 语义）
配置环境变量即可无缝切回真实服务。
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .config import CONFIG
from .utils import jsonl_read, jsonl_rewrite, now_iso, sha1_text

try:
    import redis as _redis
except Exception:  # pragma: no cover
    _redis = None
try:
    import pymongo as _pymongo
except Exception:  # pragma: no cover
    _pymongo = None
try:
    import pymysql as _pymysql
except Exception:  # pragma: no cover
    _pymysql = None


class TTLStore:
    """短期记忆存储：Redis TTL，或进程内同语义字典。"""

    def __init__(self, url: str = "", namespace: str = "wo033:short") -> None:
        self.namespace = namespace
        self._data: Dict[str, Dict] = {}
        self._lock = threading.Lock()
        self.redis = None
        if url and _redis is not None:
            try:
                self.redis = _redis.Redis.from_url(url, decode_responses=True)
                self.redis.ping()
            except Exception:
                self.redis = None
        self.backend = "redis" if self.redis else "memory-ttl"

    def _key(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    def set(self, key: str, value: Dict, ttl_s: int = 1800) -> None:
        if self.redis is not None:  # pragma: no cover
            self.redis.setex(self._key(key), ttl_s, json.dumps(value, ensure_ascii=False))
            return
        with self._lock:
            self._data[self._key(key)] = {"value": value, "expire_at": time.time() + ttl_s,
                                          "ttl_s": ttl_s, "updated_at": now_iso()}

    def get(self, key: str) -> Optional[Dict]:
        if self.redis is not None:  # pragma: no cover
            raw = self.redis.get(self._key(key))
            return json.loads(raw) if raw else None
        with self._lock:
            entry = self._data.get(self._key(key))
            if not entry:
                return None
            if entry["expire_at"] <= time.time():
                self._data.pop(self._key(key), None)
                return None
            return entry["value"]

    def append_message(self, key: str, message: Dict, ttl_s: int = 1800,
                       max_turns: int = 12) -> Dict:
        history = self.get(key) or {"messages": []}
        history["messages"].append(message)
        history["messages"] = history["messages"][-max_turns:]
        history["updated_at"] = now_iso()
        self.set(key, history, ttl_s)
        return history

    def keys(self) -> List[str]:
        if self.redis is not None:  # pragma: no cover
            return list(self.redis.keys(f"{self.namespace}:*"))
        now = time.time()
        with self._lock:
            return [k for k, v in self._data.items() if v["expire_at"] > now]

    def cleanup(self) -> int:
        """清理过期 key，返回清理数量（Session 超时策略）。"""
        if self.redis is not None:  # pragma: no cover
            return 0
        now = time.time()
        with self._lock:
            expired = [k for k, v in self._data.items() if v["expire_at"] <= now]
            for key in expired:
                self._data.pop(key, None)
        return len(expired)

    def ttl(self, key: str) -> int:
        if self.redis is not None:  # pragma: no cover
            return int(self.redis.ttl(self._key(key)))
        with self._lock:
            entry = self._data.get(self._key(key))
            return int(max(0, entry["expire_at"] - time.time())) if entry else -1

    def stats(self) -> Dict:
        with self._lock:
            entries = len([v for v in self._data.values() if v["expire_at"] > time.time()])
        return {"backend": self.backend, "active_keys": entries,
                "namespace": self.namespace}


class DocumentStore:
    """情景记忆存储：MongoDB 集合，本地降级为 JSONL 集合。"""

    def __init__(self, uri: str = "", db_name: str = "wo033_agent") -> None:
        self.db_name = db_name
        self.collection_dir = CONFIG.STORE_DIR / "mongo"
        self.collection_dir.mkdir(parents=True, exist_ok=True)
        self.client = None
        self.db = None
        if uri and _pymongo is not None:
            try:
                self.client = _pymongo.MongoClient(uri, serverSelectionTimeoutMS=1500)
                self.client.admin.command("ping")
                self.db = self.client[db_name]
            except Exception:
                self.client = self.db = None
        self.backend = "mongodb" if self.db is not None else "jsonl-collection"

    def _file(self, collection: str) -> Path:
        return self.collection_dir / f"{collection}.jsonl"

    def insert_one(self, collection: str, doc: Dict) -> str:
        if self.db is not None:  # pragma: no cover
            result = self.db[collection].insert_one(doc)
            return str(result.inserted_id)
        doc = {**doc, "_id": doc.get("_id") or f"{collection}-{sha1_text(json.dumps(doc, sort_keys=True, default=str))[:12]}"}
        with self._file(collection).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(doc, ensure_ascii=False, default=str) + "\n")
        return str(doc["_id"])

    def find(self, collection: str, filters: Optional[Dict] = None,
             limit: int = 100) -> List[Dict]:
        filters = filters or {}
        if self.db is not None:  # pragma: no cover
            return list(self.db[collection].find(filters).limit(limit))
        rows = []
        for row in jsonl_read(self._file(collection)):
            if all(row.get(k) == v for k, v in filters.items()):
                rows.append(row)
            if len(rows) >= limit:
                break
        return rows

    def upsert_by_hash(self, collection: str, doc: Dict, hash_field: str = "content_hash") -> Dict:
        existing = self.find(collection, {hash_field: doc.get(hash_field)})
        if existing:
            return {"dedup": True, "document": existing[0]}
        self.insert_one(collection, doc)
        return {"dedup": False, "document": doc}

    def archive(self, collection: str, before_iso: str, archive_collection: str) -> int:
        """将早于 before_iso 的文档移动到归档集合。"""
        if self.db is not None:  # pragma: no cover
            query = {"created_at": {"$lt": before_iso}}
            docs = list(self.db[collection].find(query))
            if docs:
                self.db[archive_collection].insert_many(docs)
                self.db[collection].delete_many(query)
            return len(docs)
        rows = jsonl_read(self._file(collection))
        keep, move = [], []
        for row in rows:
            (move if str(row.get("created_at", "")) < before_iso else keep).append(row)
        if move:
            with self._file(archive_collection).open("a", encoding="utf-8") as fh:
                for row in move:
                    fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        jsonl_rewrite(self._file(collection), keep)
        return len(move)

    def count(self, collection: str) -> int:
        if self.db is not None:  # pragma: no cover
            return int(self.db[collection].count_documents({}))
        return len(jsonl_read(self._file(collection)))

    def stats(self) -> Dict:
        return {"backend": self.backend, "db": self.db_name,
                "collections": sorted(p.stem for p in self.collection_dir.glob("*.jsonl"))}


class SQLMetadataStore:
    """长期记忆元数据：MySQL，降级 SQLite（相同表结构）。"""

    def __init__(self) -> None:
        self.path = CONFIG.STORE_DIR / "memory_meta.db"
        self.conn = None
        self.backend = "sqlite"
        if CONFIG.MYSQL_HOST and _pymysql is not None:
            try:  # pragma: no cover
                self.conn = _pymysql.connect(
                    host=CONFIG.MYSQL_HOST, port=CONFIG.MYSQL_PORT,
                    user=CONFIG.MYSQL_USER, password=CONFIG.MYSQL_PASSWORD,
                    database=CONFIG.MYSQL_DB, charset="utf8mb4", autocommit=True)
                self.backend = "mysql"
            except Exception:
                self.conn = None
        if self.conn is None:
            self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        placeholder = "%s" if self.backend == "mysql" else "?"
        ddl = f"""
        CREATE TABLE IF NOT EXISTS memory_meta (
            id INTEGER PRIMARY KEY {'AUTO_INCREMENT' if self.backend == 'mysql' else 'AUTOINCREMENT'},
            memory_id VARCHAR(64) UNIQUE,
            entity_id VARCHAR(128), device_id VARCHAR(128),
            memory_type VARCHAR(32), source_type VARCHAR(16),
            content TEXT, content_hash VARCHAR(64),
            source VARCHAR(255), created_at VARCHAR(40),
            expire_at VARCHAR(40), archived INTEGER DEFAULT 0
        )"""
        self.conn.execute(ddl)
        self.conn.commit()

    def upsert(self, row: Dict) -> Dict:
        existing = self.query_one(row["memory_id"])
        if existing:
            return {"upserted": False, "row": existing}
        placeholder = "%s" if self.backend == "mysql" else "?"
        cols = ["memory_id", "entity_id", "device_id", "memory_type", "source_type",
                "content", "content_hash", "source", "created_at", "expire_at", "archived"]
        sql = (f"INSERT INTO memory_meta ({','.join(cols)}) VALUES "
               f"({','.join([placeholder] * len(cols))})")
        self.conn.execute(sql, [row.get(c) for c in cols])
        self.conn.commit()
        return {"upserted": True, "row": row}

    def query_one(self, memory_id: str) -> Optional[Dict]:
        placeholder = "%s" if self.backend == "mysql" else "?"
        cur = self.conn.execute(f"SELECT * FROM memory_meta WHERE memory_id={placeholder}",
                                (memory_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def query(self, entity_id: str = "", memory_type: str = "", limit: int = 20) -> List[Dict]:
        clauses, params = ["archived=0"], []
        if entity_id:
            clauses.append(f"entity_id={'%s' if self.backend == 'mysql' else '?'}")
            params.append(entity_id)
        if memory_type:
            clauses.append(f"memory_type={'%s' if self.backend == 'mysql' else '?'}")
            params.append(memory_type)
        sql = f"SELECT * FROM memory_meta WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT {int(limit)}"
        cur = self.conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def archive_expired(self, now: str) -> int:
        placeholder = "%s" if self.backend == "mysql" else "?"
        cur = self.conn.execute(
            f"UPDATE memory_meta SET archived=1 WHERE expire_at<{placeholder} AND archived=0", (now,))
        self.conn.commit()
        return int(cur.rowcount or 0)

    def stats(self) -> Dict:
        cur = self.conn.execute("SELECT COUNT(*) AS c FROM memory_meta")
        total = cur.fetchone()[0]
        cur = self.conn.execute("SELECT COUNT(*) AS c FROM memory_meta WHERE archived=0")
        active = cur.fetchone()[0]
        return {"backend": self.backend, "total": total, "active": active,
                "path": str(self.path) if self.backend == "sqlite" else CONFIG.MYSQL_DB}


def storage_meta() -> Dict:
    """统一披露当前存储后端，供验收报告与 /metrics 使用。"""
    return {
        "redis": {"configured": bool(CONFIG.REDIS_URL), "module": _redis is not None},
        "mongodb": {"configured": bool(CONFIG.MONGO_URI), "module": _pymongo is not None},
        "mysql": {"configured": bool(CONFIG.MYSQL_HOST), "module": _pymysql is not None},
        "scada": {"configured": bool(CONFIG.SCADA_URL),
                  "mode": "REAL" if CONFIG.SCADA_URL else "MOCK"},
        "mock_policy": "MOCK 数据均在响应与证据中标记 data_status=MOCK，不冒充真实现场采集",
    }
