# -*- coding: utf-8 -*-
"""分层存储组合：MySQL(主数据) + Redis(队列/缓存) + MongoDB(全文/日志)。

本机无外部服务时分别为 SQLite / 进程内 TTL / JSONL，但对外暴露同一套方法；
``meta()`` 返回真实后端与降级原因，接口响应和验收报告据此标注 MOCK/FALLBACK。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional

from ..config import CONFIG
from .mongo_store import MongoStore
from .mysql_store import WorkOrderDB
from .redis_store import RedisStore


class LayeredStore:
    """三层存储门面，业务层只依赖这一个对象。"""

    def __init__(self, base_dir: Optional[Path] = None,
                 mysql_path: Optional[Path] = None) -> None:
        base = Path(base_dir) if base_dir else CONFIG.STORE_DIR
        base.mkdir(parents=True, exist_ok=True)
        self.base_dir = base
        self.mysql = WorkOrderDB(mysql_path or base / "workorder.db")
        self.mongo = MongoStore(uri=CONFIG.MONGO_URI, db_name=CONFIG.MONGO_DB,
                                base_dir=base / "mongo")
        self.redis = RedisStore(url=CONFIG.REDIS_URL)

    def meta(self) -> Dict:
        return {
            "mysql": {"configured": bool(CONFIG.MYSQL_HOST),
                      "backend": self.mysql.backend,
                      "fallback": "SQLite（同表结构，迁移脚本见 migrations/）"
                      if self.mysql.backend == "sqlite" else None},
            "redis": {"configured": bool(CONFIG.REDIS_URL),
                      "backend": self.redis.backend,
                      "fallback": "进程内 TTL + 队列" if self.redis.backend != "redis" else None},
            "mongodb": {"configured": bool(CONFIG.MONGO_URI),
                        "backend": self.mongo.backend,
                        "fallback": "JSONL 集合" if self.mongo.backend != "mongodb" else None},
            "mock_policy": "MOCK 数据在响应字段、库存来源与知识案例中显式标注，不冒充真实系统",
        }

    def stats(self) -> Dict:
        return {"mysql": self.mysql.stats(), "redis": self.redis.stats(),
                "mongodb": self.mongo.stats(), "backend_meta": self.meta()}


def build_store(base_dir: Optional[Path] = None) -> LayeredStore:
    """按环境变量装配；测试可传入临时目录隔离。"""
    return LayeredStore(base_dir=base_dir)


STORE: Optional[LayeredStore] = None


def get_store() -> LayeredStore:
    """进程级单例（API 使用；测试建议直接 build_store(tmp_path)）。"""
    global STORE
    if STORE is None:
        STORE = build_store()
    return STORE


def reset_store() -> None:
    """测试辅助：清空单例，避免跨用例污染。"""
    global STORE
    STORE = None


def env_flag(key: str, default: str = "0") -> bool:
    return os.getenv(key, default) == "1"
