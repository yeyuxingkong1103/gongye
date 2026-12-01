"""资产盘点：扫描 8 大目录 17+ 份 Markdown 资产，生成 manifest.json + 资产台账（SQLite/MySQL）。

落地工单03-1 任务1：统计文件数量/格式/大小/分类、唯一资产 ID 与来源哈希、来源仓库路径与 Commit SHA。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from industrial_diag.config import settings
from industrial_diag.storage import get_rdb
from industrial_diag.utils.hashing import sha256_hex
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

# 8 大业务分类目录（对应 lian-automation/Electrical-Equipment-Maintenance-System）
BUSINESS_DIRS = [
    "制度文件", "故障库", "点检标准", "备件管理", "台账与票样",
    "应急演练", "保养计划", "培训材料",
]


def _init_ledger() -> None:
    rdb = get_rdb()
    rdb.execute(
        """CREATE TABLE IF NOT EXISTS asset_ledger (
            asset_id TEXT PRIMARY KEY,
            rel_path TEXT NOT NULL,
            filename TEXT NOT NULL,
            category TEXT,
            file_format TEXT,
            size_bytes INTEGER,
            source_hash TEXT NOT NULL,
            repo_path TEXT,
            commit_sha TEXT,
            page_count INTEGER,
            parse_status TEXT DEFAULT 'pending',
            created_at REAL
        )"""
    )


def scan_assets() -> list[dict]:
    """扫描 raw_dir 下 8 大目录，返回资产清单。"""
    raw = settings.raw_dir
    assets: list[dict] = []
    for cat in BUSINESS_DIRS:
        cat_dir = raw / cat
        if not cat_dir.exists():
            logger.warning("分类目录不存在: %s", cat)
            continue
        for f in sorted(cat_dir.rglob("*")):
            if not f.is_file():
                continue
            if f.suffix.lower() not in (".md", ".markdown", ".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg"):
                continue
            data = f.read_bytes()
            rel = f.relative_to(raw).as_posix()
            assets.append({
                "asset_id": sha256_hex(rel, length=12),
                "rel_path": rel,
                "filename": f.name,
                "category": cat,
                "file_format": f.suffix.lower().lstrip("."),
                "size_bytes": len(data),
                "source_hash": sha256_hex(data, length=16),
                "repo_path": f"lian-automation/Electrical-Equipment-Maintenance-System/{rel}",
                "commit_sha": settings.project.get("commit_sha", "local-snapshot"),
                "page_count": 1 if f.suffix.lower() in (".md", ".markdown") else None,
                "parse_status": "pending",
                "created_at": time.time(),
            })
    return assets


def write_manifest(assets: list[dict]) -> Path:
    """写 manifest.json（随 Commit 归档；原始数据本身 .gitignore 忽略）。"""
    manifest = {
        "project": settings.project.get("name"),
        "repo": settings.project.get("repo"),
        "commit_sha": settings.project.get("commit_sha", "local-snapshot"),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_files": len(assets),
        "categories": {c: len([a for a in assets if a["category"] == c]) for c in BUSINESS_DIRS},
        "assets": assets,
    }
    settings.manifest_path.parent.mkdir(parents=True, exist_ok=True)
    settings.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("资产清单写入 %s（共 %d 份）", settings.manifest_path, len(assets))
    return settings.manifest_path


def upsert_ledger(assets: list[dict]) -> None:
    _init_ledger()
    rdb = get_rdb()
    rows = [(
        a["asset_id"], a["rel_path"], a["filename"], a["category"], a["file_format"],
        a["size_bytes"], a["source_hash"], a["repo_path"], a["commit_sha"],
        a.get("page_count"), a.get("parse_status", "pending"), a["created_at"],
    ) for a in assets]
    rdb.executemany(
        """INSERT OR REPLACE INTO asset_ledger
        (asset_id, rel_path, filename, category, file_format, size_bytes, source_hash,
         repo_path, commit_sha, page_count, parse_status, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        rows,
    )
    logger.info("资产台账 upsert %d 条", len(rows))


def run_inventory() -> list[dict]:
    assets = scan_assets()
    write_manifest(assets)
    upsert_ledger(assets)
    return assets


if __name__ == "__main__":
    a = run_inventory()
    print(f"盘点完成：{len(a)} 份资产，分类统计：")
    for c in BUSINESS_DIRS:
        print(f"  {c}: {len([x for x in a if x['category']==c])}")
