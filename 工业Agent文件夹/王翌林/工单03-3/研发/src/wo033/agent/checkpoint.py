# -*- coding: utf-8 -*-
"""LangGraph Checkpointer：MemorySaver（开发态）/ SQLite（持久化态，Redis 同语义可替换）。

thread_id = session_id；中断后可用同一 thread_id + Command(resume=...) 恢复。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Dict, Tuple

from langgraph.checkpoint.memory import MemorySaver

from ..common.config import CONFIG


def build_checkpointer(kind: str = "memory", path: Path | None = None) -> Tuple[object, Dict]:
    """返回 (checkpointer, meta)。SQLite 需保持连接存活。"""
    if kind == "sqlite":
        db_path = Path(path or CONFIG.STORE_DIR / "checkpoints.db")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        try:
            from langgraph.checkpoint.sqlite import SqliteSaver

            saver = SqliteSaver(conn)
            return saver, {"backend": "sqlite", "path": str(db_path), "conn": conn}
        except Exception as exc:
            conn.close()
            return MemorySaver(), {"backend": "memory-fallback",
                                   "reason": f"{type(exc).__name__}: {exc}"}
    return MemorySaver(), {"backend": "memory", "path": ""}


async def build_async_sqlite_saver(path: Path | None = None):
    """异步图（ainvoke）使用 AsyncSqliteSaver；连接需保持存活。"""
    db_path = Path(path or CONFIG.STORE_DIR / "checkpoints.db")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        conn = await aiosqlite.connect(str(db_path))
        saver = AsyncSqliteSaver(conn)
        await saver.setup()
        return saver, {"backend": "async-sqlite", "path": str(db_path), "conn": conn}
    except Exception as exc:
        return MemorySaver(), {"backend": "memory-fallback",
                               "reason": f"{type(exc).__name__}: {exc}"}
