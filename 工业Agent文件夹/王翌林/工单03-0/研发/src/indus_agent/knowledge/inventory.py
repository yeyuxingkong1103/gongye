# -*- coding: utf-8 -*-
"""任务1：工业维护文档资产盘点与台账。

扫描 data/knowledge 下 8 大业务目录，统计文件数/格式/大小/哈希/等效页数，
写入 SQLite 资产台账（模拟 MySQL）与 asset_manifest.json，支持按资产 ID 反查
源文件与 Commit SHA。无法解析的文件写入 parse_errors.jsonl，不静默跳过。
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.storage import SqliteDB, json_write

SUPPORTED = {".md", ".txt", ".json", ".csv", ".html", ".svg", ".png", ".jpg", ".jpeg", ".pdf", ".docx", ".xlsx"}


@dataclass
class Asset:
    doc_id: str
    path: str
    category: str
    fmt: str
    size: int
    sha256: str
    pages: int
    commit_sha: str
    parsed_at: str
    parse_status: str = "PARSED"
    note: str = ""

    def to_row(self) -> Dict:
        return {
            "doc_id": self.doc_id, "path": self.path, "category": self.category,
            "fmt": self.fmt, "size": self.size, "sha256": self.sha256,
            "pages": self.pages, "chunks": 0, "commit_sha": self.commit_sha,
            "parsed_at": self.parsed_at,
            "meta_json": json.dumps({"note": self.note, "parse_status": self.parse_status},
                                    ensure_ascii=False),
        }


class AssetInventory:
    """资产盘点器。"""

    def __init__(self, kb_dir: Path = CONFIG.KNOWLEDGE_DIR, db: SqliteDB | None = None) -> None:
        self.kb_dir = Path(kb_dir)
        self.db = db or SqliteDB()
        self.commit_sha = self._git_sha()
        self.errors: List[Dict] = []

    @staticmethod
    def _git_sha() -> str:
        try:
            return subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"], cwd=str(CONFIG.BASE_DIR),
                stderr=subprocess.DEVNULL, text=True,
            ).strip()
        except Exception:
            return "WORKTREE"

    @staticmethod
    def _sha256(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(65536), b""):
                h.update(block)
        return h.hexdigest()

    def scan(self) -> List[Asset]:
        assets: List[Asset] = []
        for path in sorted(self.kb_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.kb_dir)
            category = rel.parts[0] if len(rel.parts) > 1 else "未分类"
            fmt = path.suffix.lower()
            if fmt not in SUPPORTED:
                self.errors.append({
                    "file": str(rel), "error_type": "UNSUPPORTED_FORMAT",
                    "retries": 0, "ts": datetime.now().isoformat(timespec="seconds"),
                })
                continue
            text = path.read_text(encoding="utf-8", errors="ignore") if fmt in {".md", ".txt"} else ""
            pages = max(1, math.ceil(len(text.splitlines()) / 40)) if text else 1
            doc_id = "DOC-" + hashlib.sha1(str(rel).encode()).hexdigest()[:10].upper()
            assets.append(Asset(
                doc_id=doc_id, path=str(rel), category=category, fmt=fmt,
                size=path.stat().st_size, sha256=self._sha256(path), pages=pages,
                commit_sha=self.commit_sha,
                parsed_at=datetime.now().isoformat(timespec="seconds"),
            ))
        return assets

    def persist(self, assets: List[Asset]) -> Dict:
        for a in assets:
            self.db.upsert("documents", a.to_row(), pk="doc_id")
        categories = {}
        for a in assets:
            categories[a.category] = categories.get(a.category, 0) + 1
        manifest = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "commit_sha": self.commit_sha,
            "doc_count": len(assets),
            "category_count": len(categories),
            "categories": categories,
            "assets": [asdict(a) for a in assets],
        }
        json_write(CONFIG.STORE_DIR / "asset_manifest.json", manifest)
        if self.errors:
            err_path = CONFIG.STORE_DIR / "parse_errors.jsonl"
            with err_path.open("a", encoding="utf-8") as fh:
                for e in self.errors:
                    fh.write(json.dumps(e, ensure_ascii=False) + "\n")
        return manifest

    def run(self) -> Dict:
        assets = self.scan()
        return self.persist(assets)

    def get_document(self, doc_id: str) -> Dict | None:
        rows = self.db.query("SELECT * FROM documents WHERE doc_id=?", (doc_id,))
        return rows[0] if rows else None
