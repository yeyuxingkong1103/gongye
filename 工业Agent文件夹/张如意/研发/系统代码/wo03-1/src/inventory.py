"""工单03-1 任务1：工业维护文档资产盘点 + 分层存储模拟。

分层存储降级映射（本机无 MySQL/MongoDB/Redis，见 _CONVENTIONS.md 4.2）：
  结构化元数据(MySQL 资产台账) -> SQLite 表 asset_ledger（wo03-1/data/wo03-1_assets.sqlite3）
  解析中间产物(MongoDB)       -> JSON 文件（wo03-1/data/artifacts/）
  热访问目录快照(Redis)        -> JSON 文件（wo03-1/data/artifacts/wo03-1_inventory.json）
所有条目带 asset_id 与来源哈希 sha256_12，可反查源文件。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from common.config import KB, REAL_KB
from common.retrieval import load_docs

from paths import ARTIFACTS, DB_PATH

TABLE_DDL = """
CREATE TABLE IF NOT EXISTS asset_ledger (
    asset_id     TEXT PRIMARY KEY,
    doc_path     TEXT NOT NULL,
    category     TEXT NOT NULL,
    fmt          TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL,
    sha256_12    TEXT NOT NULL,
    commit_sha   TEXT NOT NULL,
    data_status  TEXT NOT NULL,
    parse_status TEXT NOT NULL,
    source_type  TEXT NOT NULL
)
"""


def _format_scan() -> dict:
    """按扩展名真实扫描知识库全部文件（含图片/配置，区分业务 MD 口径）。"""
    by_ext: dict[str, list[str]] = {}
    for p in sorted(KB.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower().lstrip(".") or "noext"
        rel = str(p.relative_to(KB)).replace("\\", "/")
        by_ext.setdefault(ext, []).append(rel)
    return {
        "by_format": {k: {"count": len(v), "files": v} for k, v in sorted(by_ext.items())},
        "total_files": sum(len(v) for v in by_ext.values()),
    }


def _write_ledger(files_by_cat: dict[str, list[dict]]) -> int:
    """SQLite 资产台账写入（INSERT OR REPLACE 幂等）。"""
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(TABLE_DDL)
        rows = []
        for cat, items in files_by_cat.items():
            for f in items:
                rows.append((
                    f"AST-{f['sha256_12']}", f["source"], cat, f["format"],
                    f["size_bytes"], f["sha256_12"], "N/A(non-git data dir)",
                    f["data_status"], "OK", "KNOWLEDGE",
                ))
        conn.executemany(
            "INSERT OR REPLACE INTO asset_ledger "
            "(asset_id, doc_path, category, fmt, size_bytes, sha256_12, "
            "commit_sha, data_status, parse_status, source_type) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)", rows,
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def ledger_rows() -> list[dict]:
    """读回资产台账，验证持久化（测试用）。"""
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.execute("SELECT * FROM asset_ledger ORDER BY doc_path")
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def asset_inventory() -> dict:
    """8 大目录 17 份业务 Markdown 盘点：文件名/格式/大小/分类/来源哈希。"""
    docs = load_docs()
    cats: dict[str, list[dict]] = {}
    parse_log = []
    for d in docs:
        t0 = time.perf_counter()
        p = KB / d["doc"]
        raw = p.read_bytes()
        cat = d["doc"].split("/")[0]
        cats.setdefault(cat, []).append({
            "name": p.name,
            "format": p.suffix.lower().lstrip("."),
            "size_bytes": len(raw),
            "sha256_12": hashlib.sha256(raw).hexdigest()[:12],
            "source": d["doc"],
            "data_status": REAL_KB,
        })
        parse_log.append({
            "source": d["doc"], "status": "OK",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 3),
        })

    result = {
        "total_docs": len(docs),
        "total_categories": len(cats),
        "categories": {k: {"count": len(v), "files": v} for k, v in sorted(cats.items())},
        "format_scan": _format_scan(),
        "parse_log": parse_log,
        "parse_errors": [],
        "storage_mapping": {
            "MySQL -> SQLite": f"{DB_PATH.name} : asset_ledger ({len(docs)} rows)",
            "MongoDB -> JSON": "data/artifacts/wo03-1_*.json",
            "Redis -> JSON": "data/artifacts/wo03-1_inventory.json",
        },
        "note": ("业务 MD 口径与 common.retrieval.load_docs 一致：8 大目录 17 份，"
                 "README/resume/docs/tools/.github 不计入；format_scan 为全目录真实文件扫描。"),
        "data_status": REAL_KB,
    }
    result["ledger_written"] = _write_ledger(cats)
    (ARTIFACTS / "wo03-1_inventory.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (ARTIFACTS / "wo03-1_parse_log.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in parse_log), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    r = asset_inventory()
    print(f"docs={r['total_docs']} cats={r['total_categories']} ledger={r['ledger_written']}")
