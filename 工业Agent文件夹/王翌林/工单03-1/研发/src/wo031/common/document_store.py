# -*- coding: utf-8 -*-
"""文档存储：MongoDB 优先，缺省降级为文件文档库（按集合/ID 落 JSON）。

工单要求（任务1/任务3）：
  * 解析 JSON 与图片切片等中间产物入 MongoDB，按文档 ID 建索引；
  * 知识抽取结果按设备型号 / 故障码 / 元器件编号建索引；
  * 未部署 MongoDB 时 backend=file，索引定义仍落盘，便于平滑迁移。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import CONFIG
from .utils import json_read, json_write, safe_name


class DocStore:
    """MongoDB / 文件双后端文档库。"""

    def __init__(self, uri: str = "", db_name: str = "", root: Optional[Path] = None) -> None:
        self.uri = uri or CONFIG.MONGO_URI
        self.backend = "file"
        self._lock = threading.Lock()
        self._db = None
        if self.uri:
            try:
                from pymongo import MongoClient  # type: ignore

                self._db = MongoClient(self.uri, serverSelectionTimeoutMS=1500)[
                    db_name or CONFIG.MONGO_DB
                ]
                self._db.command("ping")
                self.backend = "mongodb"
            except Exception:
                self._db = None
        self.root = Path(root or (CONFIG.STORE_DIR / "docstore"))
        self.root.mkdir(parents=True, exist_ok=True)
        self._index_file = self.root / "_indexes.json"

    # ---------------- 写入/读取 ----------------
    def put(self, collection: str, doc_id: str, doc: Dict[str, Any]) -> None:
        doc = dict(doc)
        doc.setdefault("_id", doc_id)
        if self._db is not None:
            self._db[collection].replace_one({"_id": doc_id}, doc, upsert=True)
            return
        json_write(self._path(collection, doc_id), doc)

    def get(self, collection: str, doc_id: str) -> Optional[Dict[str, Any]]:
        if self._db is not None:
            return self._db[collection].find_one({"_id": doc_id})
        return json_read(self._path(collection, doc_id))

    def list(self, collection: str, limit: int = 5000) -> List[Dict[str, Any]]:
        if self._db is not None:
            return list(self._db[collection].find({}).limit(limit))
        folder = self.root / collection
        if not folder.exists():
            return []
        rows = []
        for f in sorted(folder.glob("*.json"))[:limit]:
            data = json_read(f)
            if isinstance(data, dict):
                rows.append(data)
        return rows

    def count(self, collection: str) -> int:
        if self._db is not None:
            return int(self._db[collection].count_documents({}))
        folder = self.root / collection
        return len(list(folder.glob("*.json"))) if folder.exists() else 0

    # ---------------- 索引 ----------------
    def create_index(self, collection: str, fields: List[str], unique: bool = False) -> Dict:
        """建立单字段/复合索引；文件后端把索引定义写入 _indexes.json。"""
        name = "_".join(fields)
        meta = {"collection": collection, "fields": fields, "unique": unique, "name": name}
        if self._db is not None:
            keys = [(f, 1) for f in fields]
            self._db[collection].create_index(keys, unique=unique, name=name)
        with self._lock:
            indexes = json_read(self._index_file, {"indexes": []})
            if meta not in indexes["indexes"]:
                indexes["indexes"].append(meta)
            json_write(self._index_file, indexes)
        return meta

    def find(self, collection: str, field: str, value: Any, limit: int = 50) -> List[Dict]:
        """等值查询（Mongo 走查询，文件后端做内存过滤）。"""
        if self._db is not None:
            return list(self._db[collection].find({field: value}).limit(limit))
        return [d for d in self.list(collection) if d.get(field) == value][:limit]

    def index_meta(self) -> Dict:
        return json_read(self._index_file, {"indexes": []})

    def _path(self, collection: str, doc_id: str) -> Path:
        return self.root / safe_name(collection) / f"{safe_name(doc_id)}.json"
