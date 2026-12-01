# -*- coding: utf-8 -*-
"""检索明细存储：优先 MongoDB，未部署时降级为按集合分文件的 JSONL 文档库。

工单要求把 Query、各路召回、RRF 分数、Reranker 分数、最终 Top-3、耗时、Token、
配置版本、Commit SHA 写入 MongoDB 评测集合，供工单05 Trace/Badcase 关联分析。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from .config import CONFIG
from .utils import append_jsonl, json_write, now_iso, read_jsonl


class TraceStore:
    """MongoDB 优先；否则本地 JSONL（同集合语义）。"""

    def __init__(self, uri: str | None = None, db_name: str | None = None) -> None:
        self.uri = uri if uri is not None else CONFIG.MONGO_URI
        self.db_name = db_name or CONFIG.MONGO_DB
        self.backend = "jsonl-fallback"
        self._db = None
        self._dir = CONFIG.STORE_DIR / "mongo_eval"
        self._dir.mkdir(parents=True, exist_ok=True)
        if self.uri:
            try:
                from pymongo import MongoClient  # type: ignore

                client = MongoClient(self.uri, serverSelectionTimeoutMS=1500)
                client.admin.command("ping")
                self._db = client[self.db_name]
                self.backend = "mongodb"
            except Exception:
                self._db = None
                self.backend = "jsonl-fallback（MongoDB 不可用，降级）"

    # ---------------- 写入 ----------------
    def insert_many(self, collection: str, rows: List[Dict]) -> int:
        if not rows:
            return 0
        stamped = [dict(r, _created_at=now_iso()) for r in rows]
        if self._db is not None:
            self._db[collection].insert_many(stamped)
            return len(stamped)
        append_jsonl(self._dir / f"{collection}.jsonl", stamped)
        return len(stamped)

    def replace_collection(self, collection: str, rows: List[Dict]) -> int:
        """整批评测前清空同名集合，避免重复运行叠加。"""
        if self._db is not None:
            self._db[collection].delete_many({})
            return self.insert_many(collection, rows)
        path = self._dir / f"{collection}.jsonl"
        if path.exists():
            path.unlink()
        return self.insert_many(collection, rows)

    # ---------------- 读取 ----------------
    def find(self, collection: str, config_version: str | None = None,
             limit: int = 1000) -> List[Dict]:
        query = {"config_version": config_version} if config_version else {}
        if self._db is not None:
            cursor = self._db[collection].find(query, {"_id": 0}).limit(limit)
            return list(cursor)
        rows = read_jsonl(self._dir / f"{collection}.jsonl")
        if config_version:
            rows = [r for r in rows if r.get("config_version") == config_version]
        return rows[:limit]

    def counts(self) -> Dict[str, int]:
        result: Dict[str, int] = {}
        if self._db is not None:
            for name in self._db.list_collection_names():
                result[name] = self._db[name].count_documents({})
            return result
        for path in sorted(self._dir.glob("*.jsonl")):
            result[path.stem] = len(read_jsonl(path))
        return result

    def meta(self) -> Dict:
        return {"backend": self.backend, "db": self.db_name,
                "path": str(self._dir) if self._db is None else self.uri.split("@")[-1],
                "collections": self.counts()}

    def persist_meta(self) -> None:
        json_write(CONFIG.STORAGE_META, {
            "mongo": self.meta(),
            "note": "未部署 MongoDB 时使用同集合语义的本地 JSONL，字段与索引完全一致",
        })
