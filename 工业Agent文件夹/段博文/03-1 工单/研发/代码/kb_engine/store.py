# -*- coding: utf-8 -*-
"""分层存储适配器：MySQL/SQLite、MongoDB/JSON、Redis/进程内缓存。

每个适配器都遵循同一接口：
- 配置了真实服务地址时走服务模式（MySQL / MongoDB / Redis）；
- 未配置时退化为本地模式（SQLite / JSON 文件 / TTL 字典）。
这样开发机、答辩演示机、服务器部署三套环境的业务代码完全一致。
"""
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config
from .utils import read_json, write_json


class AssetLedgerStore:
    """资产台账（结构化元数据）存储：MySQL 优先，默认 SQLite。"""

    COLUMNS = [
        "asset_id", "rel_path", "file_name", "file_ext", "biz_category",
        "size_bytes", "source_hash", "repo_commit", "parser", "page_count",
        "status", "elapsed_ms", "error_type",
    ]

    def __init__(self) -> None:
        self.backend = "sqlite"
        self._conn = None
        if config.MYSQL_DSN:
            try:  # 延迟导入，未安装 pymysql 时不影响本地模式
                from sqlalchemy import create_engine, text  # type: ignore
                self._engine = create_engine(config.MYSQL_DSN, pool_pre_ping=True)
                self._text = text
                self.backend = "mysql"
                self._init_mysql()
            except Exception:  # noqa: BLE001 - 服务不可用时自动降级
                self.backend = "sqlite"
        if self.backend == "sqlite":
            config.SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(config.SQLITE_PATH), check_same_thread=False)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS kb_asset ("
                "asset_id TEXT PRIMARY KEY, rel_path TEXT, file_name TEXT, file_ext TEXT, "
                "biz_category TEXT, size_bytes INTEGER, source_hash TEXT, repo_commit TEXT, "
                "parser TEXT, page_count INTEGER, status TEXT, elapsed_ms REAL, error_type TEXT)"
            )
            self._conn.commit()

    def _init_mysql(self) -> None:
        """创建 MySQL 表（与 SQLite 字段一致）。"""
        ddl = """
        CREATE TABLE IF NOT EXISTS kb_asset (
          asset_id VARCHAR(32) PRIMARY KEY, rel_path VARCHAR(512), file_name VARCHAR(255),
          file_ext VARCHAR(16), biz_category VARCHAR(64), size_bytes BIGINT,
          source_hash CHAR(64), repo_commit CHAR(40), parser VARCHAR(64), page_count INT,
          status VARCHAR(16), elapsed_ms DOUBLE, error_type VARCHAR(128)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """
        with self._engine.begin() as conn:  # type: ignore[attr-defined]
            conn.execute(self._text(ddl))

    def upsert(self, record: Dict[str, Any]) -> None:
        """写入或更新一条资产记录（按 asset_id 去重）。"""
        values = [record.get(c) for c in self.COLUMNS]
        if self.backend == "mysql":
            placeholders = ", ".join(f":{c}" for c in self.COLUMNS)
            updates = ", ".join(f"{c}=VALUES({c})" for c in self.COLUMNS[1:])
            sql = f"INSERT INTO kb_asset ({','.join(self.COLUMNS)}) VALUES ({placeholders}) ON DUPLICATE KEY UPDATE {updates}"
            with self._engine.begin() as conn:  # type: ignore[attr-defined]
                conn.execute(self._text(sql), dict(zip(self.COLUMNS, values)))
            return
        cols = ",".join(self.COLUMNS)
        ph = ",".join("?" for _ in self.COLUMNS)
        self._conn.execute(f"INSERT OR REPLACE INTO kb_asset ({cols}) VALUES ({ph})", values)  # type: ignore[union-attr]
        self._conn.commit()  # type: ignore[union-attr]

    def all(self) -> List[Dict[str, Any]]:
        """读取全部资产记录。"""
        if self.backend == "mysql":
            with self._engine.connect() as conn:  # type: ignore[attr-defined]
                rows = conn.execute(self._text(f"SELECT {','.join(self.COLUMNS)} FROM kb_asset")).fetchall()
            return [dict(zip(self.COLUMNS, r)) for r in rows]
        cur = self._conn.execute(f"SELECT {','.join(self.COLUMNS)} FROM kb_asset")  # type: ignore[union-attr]
        return [dict(zip(self.COLUMNS, r)) for r in cur.fetchall()]

    def get(self, asset_id: str) -> Optional[Dict[str, Any]]:
        """按资产 ID 反查元数据（验收要求：可按 ID 追溯源文件）。"""
        for row in self.all():
            if row["asset_id"] == asset_id:
                return row
        return None


class DocumentStore:
    """解析产物存储：MongoDB 优先，默认按文档 ID 落 JSON 文件。"""

    def __init__(self) -> None:
        self.backend = "json"
        self._coll = None
        if config.MONGO_URI:
            try:
                from pymongo import MongoClient  # type: ignore
                client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=1500)
                client.admin.command("ping")
                self._coll = client[config.MONGO_DB]["parsed_documents"]
                self._coll.create_index("doc_id", unique=True)
                self.backend = "mongodb"
            except Exception:  # noqa: BLE001
                self.backend = "json"
        self.local_dir = config.DATA_DIR / "mongo_json"
        self.local_dir.mkdir(parents=True, exist_ok=True)

    def save(self, doc: Dict[str, Any]) -> None:
        """按 doc_id 幂等写入解析结果。"""
        if self.backend == "mongodb":
            self._coll.replace_one({"doc_id": doc["doc_id"]}, doc, upsert=True)  # type: ignore[union-attr]
            return
        write_json(self.local_dir / f"{doc['doc_id']}.json", doc)

    def get(self, doc_id: str) -> Optional[Dict[str, Any]]:
        """读取单份解析结果。"""
        if self.backend == "mongodb":
            return self._coll.find_one({"doc_id": doc_id}, {"_id": 0})  # type: ignore[union-attr]
        return read_json(self.local_dir / f"{doc_id}.json")

    def all(self) -> List[Dict[str, Any]]:
        """读取全部解析结果（用于统计与质量校验）。"""
        if self.backend == "mongodb":
            return list(self._coll.find({}, {"_id": 0}))  # type: ignore[union-attr]
        return [read_json(p, {}) for p in sorted(self.local_dir.glob("*.json"))]


class CacheStore:
    """热数据缓存：Redis 优先，默认进程内 TTL 字典（持久化到 JSON 便于复现）。"""

    def __init__(self, namespace: str = "kb") -> None:
        self.namespace = namespace
        self.backend = "local"
        self._redis = None
        if config.REDIS_URL:
            try:
                import redis  # type: ignore
                client = redis.from_url(config.REDIS_URL, socket_connect_timeout=1)
                client.ping()
                self._redis = client
                self.backend = "redis"
            except Exception:  # noqa: BLE001
                self.backend = "local"
        self._data: Dict[str, Any] = {}
        self._lock = threading.Lock()

    def set(self, key: str, value: Any, ttl: int = 3600) -> None:
        """写入缓存并设置 TTL（秒）。"""
        full_key = f"{self.namespace}:{key}"
        if self.backend == "redis":
            self._redis.setex(full_key, ttl, json.dumps(value, ensure_ascii=False))  # type: ignore[union-attr]
            return
        with self._lock:
            self._data[full_key] = {"value": value, "expire": time.time() + ttl}

    def get(self, key: str) -> Optional[Any]:
        """读取缓存，过期返回 None。"""
        full_key = f"{self.namespace}:{key}"
        if self.backend == "redis":
            raw = self._redis.get(full_key)  # type: ignore[union-attr]
            return json.loads(raw) if raw else None
        item = self._data.get(full_key)
        if not item or item["expire"] < time.time():
            self._data.pop(full_key, None)
            return None
        return item["value"]

    def snapshot(self, path: Path) -> None:
        """把本地缓存快照写入磁盘（Redis 模式下直接记录 URL）。"""
        write_json(path, {"backend": self.backend, "items": self._data})
