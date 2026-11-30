"""Local SQLite adapters for three memory scopes; production stores are optional."""

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager

from app import core


@contextmanager
def connect():
    core.RUNTIME.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(core.RUNTIME / "memory.sqlite")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS memories (memory_id TEXT PRIMARY KEY, scope TEXT, entity_id TEXT, session_id TEXT, content TEXT, source_id TEXT, created_at TEXT, expires_at REAL)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_entity ON memories(entity_id,scope,session_id)")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def remember(scope, entity_id, session_id, content, source_id, ttl_seconds=86400):
    if scope not in {"short_term", "episodic", "long_term"}:
        raise ValueError("未知记忆范围")
    if not source_id:
        raise ValueError("记忆写入需要来源")
    digest = hashlib.sha256(
        (
            scope + entity_id + str(session_id) + json.dumps(content, sort_keys=True, ensure_ascii=False)
        ).encode()
    ).hexdigest()
    record = {
        "memory_id": "MEM-" + digest[:20],
        "scope": scope,
        "entity_id": entity_id,
        "session_id": session_id,
        "content": content,
        "source_id": source_id,
        "source_type": "MEMORY",
        "created_at": core.utc_now(),
        "expires_at": time.time() + ttl_seconds,
    }
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO memories VALUES (?,?,?,?,?,?,?,?)",
            (
                record["memory_id"],
                scope,
                entity_id,
                session_id,
                json.dumps(content, ensure_ascii=False),
                source_id,
                record["created_at"],
                record["expires_at"],
            ),
        )
    return record


def recall(entity_id, scope="long_term", session_id=None):
    with connect() as conn:
        conn.execute("DELETE FROM memories WHERE expires_at<?", (time.time(),))
        sql = "SELECT memory_id,scope,entity_id,session_id,content,source_id,created_at FROM memories WHERE entity_id=? AND scope=?"
        values = [entity_id, scope]
        if session_id:
            sql += " AND session_id=?"
            values.append(session_id)
        rows = conn.execute(sql, values).fetchall()
    return [
        {
            "memory_id": r[0],
            "scope": r[1],
            "entity_id": r[2],
            "session_id": r[3],
            "content": json.loads(r[4]),
            "source_id": r[5],
            "created_at": r[6],
            "source_type": "MEMORY",
            "warning": "历史记忆不是当前现场证据",
        }
        for r in rows
    ]
