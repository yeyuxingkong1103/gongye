# -*- coding: utf-8 -*-
"""结构化资产台账：MySQL 优先，缺省降级 SQLite（语义与表结构一致）。

用途（任务1 要求 11/12）：
  * documents 表保存文件名、格式、大小、分类、页数、来源路径、Commit SHA、
    资产 ID、SHA-256 来源哈希、解析状态；
  * 所有写入以 doc_id 为主键幂等 upsert，可按 ID 反查源文件；
  * 真实 MySQL 通过 WO31_MYSQL_DSN 接入（pymysql），未部署时 backend=sqlite。
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import CONFIG

DDL = [
    """CREATE TABLE IF NOT EXISTS documents (
        doc_id TEXT PRIMARY KEY, path TEXT, category TEXT, fmt TEXT,
        size INTEGER, sha256 TEXT, pages INTEGER, commit_sha TEXT,
        parsed_at TEXT, parse_status TEXT, note TEXT)""",
    """CREATE TABLE IF NOT EXISTS knowledge_versions (
        version TEXT PRIMARY KEY, commit_sha TEXT, snapshot_path TEXT,
        metrics_json TEXT, created_at TEXT)""",
]


class SqlLedger:
    """MySQL/SQLite 双后端资产台账。"""

    def __init__(self, dsn: str = "", sqlite_path: Optional[Path] = None) -> None:
        self.dsn = dsn or CONFIG.MYSQL_DSN
        self.backend = "sqlite"
        self._lock = threading.Lock()
        self._mysql = None
        if self.dsn:
            try:
                import pymysql  # type: ignore

                self._mysql = pymysql.connect(
                    host=_dsn_part(self.dsn, "host", "127.0.0.1"),
                    port=int(_dsn_part(self.dsn, "port", "3306")),
                    user=_dsn_part(self.dsn, "user", "root"),
                    password=_dsn_part(self.dsn, "password", ""),
                    database=_dsn_part(self.dsn, "database", "wo031"),
                    charset="utf8mb4", autocommit=True,
                )
                self.backend = "mysql"
            except Exception:
                self._mysql = None
        if self._mysql is None:
            self.path = Path(sqlite_path or (CONFIG.STORE_DIR / "ledger.db"))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            for ddl in DDL:
                self._conn.execute(ddl)
            self._conn.commit()

    # ---------------- 基础执行 ----------------
    def execute(self, sql: str, params: tuple = ()) -> None:
        with self._lock:
            if self._mysql is not None:
                with self._mysql.cursor() as cur:
                    cur.execute(sql.replace("?", "%s"), params)
            else:
                self._conn.execute(sql, params)
                self._conn.commit()

    def query(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        with self._lock:
            if self._mysql is not None:
                with self._mysql.cursor() as cur:
                    cur.execute(sql.replace("?", "%s"), params)
                    cols = [c[0] for c in cur.description]
                    return [dict(zip(cols, row)) for row in cur.fetchall()]
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def upsert(self, table: str, row: Dict[str, Any], pk: str = "doc_id") -> None:
        """按主键幂等写入：SQLite 用 ON CONFLICT，MySQL 用 ON DUPLICATE KEY。"""
        cols = list(row.keys())
        marks = ",".join("?" for _ in cols)
        values = tuple(row[c] for c in cols)
        if self._mysql is not None:
            updates = ",".join(f"{c}=VALUES({c})" for c in cols if c != pk)
            sql = (f"INSERT INTO {table} ({','.join(cols)}) VALUES ({marks}) "
                   f"ON DUPLICATE KEY UPDATE {updates}")
        else:
            updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != pk)
            sql = (f"INSERT INTO {table} ({','.join(cols)}) VALUES ({marks}) "
                   f"ON CONFLICT({pk}) DO UPDATE SET {updates}")
        self.execute(sql, values)

    def count(self, table: str) -> int:
        rows = self.query(f"SELECT COUNT(*) AS c FROM {table}")
        return int(rows[0]["c"]) if rows else 0

    def close(self) -> None:
        if self._mysql is not None:
            self._mysql.close()
        else:
            self._conn.close()


def _dsn_part(dsn: str, key: str, default: str) -> str:
    """解析 ``host=..;port=..;user=..`` 形式的 DSN 片段。"""
    for part in dsn.split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if k.strip().lower() == key:
            return v.strip()
    return default
