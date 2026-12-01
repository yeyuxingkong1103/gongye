# -*- coding: utf-8 -*-
"""文档存储：MongoDB 语义，本机降级为 JSONL 集合。

集合划分：
- workorder_docs     工单 JSON 全量快照（每次状态变更追加一个版本）
- state_logs         状态变更日志（与 MySQL status_log 双写）
- erp_inventory_logs ERP 查询原始响应（含来源、时间戳、契约版本）
- knowledge_cases    知识案例与版本
- knowledge_events   知识入库/回滚/异常事件
- tool_calls         工具调用轨迹（MCP 动态发现证据）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import CONFIG
from ..utils import jsonl_append, jsonl_read, sha1_text

try:  # 可选真实 MongoDB
    import pymongo as _pymongo
except Exception:  # pragma: no cover
    _pymongo = None


class MongoStore:
    """JSON 文档存储；MongoDB 不可用时落 JSONL，语义保持一致。"""

    def __init__(self, uri: str = "", db_name: str = "", base_dir: Optional[Path] = None) -> None:
        self.db_name = db_name or CONFIG.MONGO_DB
        self.base_dir = Path(base_dir) if base_dir else CONFIG.STORE_DIR / "mongo"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.client = None
        self.db = None
        if uri and _pymongo is not None:
            try:  # pragma: no cover
                self.client = _pymongo.MongoClient(uri, serverSelectionTimeoutMS=1500)
                self.client.admin.command("ping")
                self.db = self.client[self.db_name]
            except Exception:
                self.client = self.db = None
        self.backend = "mongodb" if self.db is not None else "jsonl-collection"

    def _file(self, collection: str) -> Path:
        return self.base_dir / f"{collection}.jsonl"

    def insert(self, collection: str, doc: Dict) -> Dict:
        doc = dict(doc)
        doc.setdefault("_id", f"{collection}-{sha1_text(json.dumps(doc, sort_keys=True, default=str))[:16]}")
        doc.setdefault("_ts", doc.get("created_at", ""))
        if self.db is not None:  # pragma: no cover
            self.db[collection].insert_one(doc)
        else:
            jsonl_append(self._file(collection), [doc])
        return doc

    def find(self, collection: str, filters: Optional[Dict] = None,
             limit: int = 200) -> List[Dict]:
        filters = filters or {}
        if self.db is not None:  # pragma: no cover
            return list(self.db[collection].find(filters).limit(limit))
        rows: List[Dict] = []
        for row in jsonl_read(self._file(collection)):
            if all(row.get(k) == v for k, v in filters.items()):
                rows.append(row)
                if len(rows) >= limit:
                    break
        return rows

    def latest(self, collection: str, filters: Optional[Dict] = None) -> Optional[Dict]:
        rows = self.find(collection, filters, limit=10_000)
        return rows[-1] if rows else None

    def search_text(self, collection: str, keyword: str, limit: int = 20) -> List[Dict]:
        """轻量全文检索（MongoDB 不可用时的降级实现）。"""
        if self.db is not None:  # pragma: no cover
            return list(self.db[collection].find(
                {"$text": {"$search": keyword}}).limit(limit))
        hits: List[Dict] = []
        for row in jsonl_read(self._file(collection)):
            if keyword in json.dumps(row, ensure_ascii=False):
                hits.append(row)
                if len(hits) >= limit:
                    break
        return hits

    def count(self, collection: str) -> int:
        if self.db is not None:  # pragma: no cover
            return int(self.db[collection].count_documents({}))
        return len(jsonl_read(self._file(collection)))

    def stats(self) -> Dict:
        collections = {}
        for path in sorted(self.base_dir.glob("*.jsonl")):
            collections[path.stem] = len(jsonl_read(path))
        return {"backend": self.backend, "db": self.db_name,
                "collections": collections, "path": str(self.base_dir)}
