# -*- coding: utf-8 -*-
"""数据库迁移执行器。

- 配置了 MySQL：按文件名顺序执行 migrations/*.sql，并写入 schema_version；
- 未配置：使用 SQLite 建表（已由 WorkOrderDB 自动完成）并打印说明。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo034.common.config import CONFIG  # noqa: E402
from wo034.common.storage.mysql_store import WorkOrderDB  # noqa: E402


def split_sql(text: str) -> list:
    statements = []
    for chunk in text.split(";"):
        clean = chunk.strip()
        if clean and not clean.startswith("--"):
            statements.append(clean)
    return statements


def main() -> None:
    db = WorkOrderDB()
    print("target backend:", db.backend)
    if db.backend == "sqlite":
        print("未配置 WO034_MYSQL_HOST：已使用 SQLite 建表（同构 DDL 见 migrations/*.sql）")
        print("表统计:", db.stats())
        return
    for path in sorted(CONFIG.MIGRATION_DIR.glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        for statement in split_sql(sql):
            db.conn.execute(statement)
        print("applied", path.name)
    print("统计:", db.stats())


if __name__ == "__main__":
    main()
