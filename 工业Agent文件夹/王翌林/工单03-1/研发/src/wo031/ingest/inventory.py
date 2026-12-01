# -*- coding: utf-8 -*-
"""任务1：工业维护文档资产盘点与台账（8 大目录 / 20+ 资产）。

流程
----
1. 递归扫描 ``data/knowledge``，按首层目录归类（8 大业务目录）；
2. 为每个资产生成唯一 ``doc_id``（路径 + 内容的短哈希）与 SHA-256 来源哈希；
3. 统计格式、大小、等效页数、Git Commit SHA；
4. 写入 MySQL 资产台账（缺省 SQLite）、MongoDB 资产目录（缺省文件库）、
   Redis 目录快照（缺省内存缓存），输出 ``asset_manifest.json``；
5. 不支持的格式（如 DWG）写入 ``parse_errors.jsonl``，不静默跳过。
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List

from ..common.cache import HotCache
from ..common.config import CONFIG
from ..common.document_store import DocStore
from ..common.storage import SqlLedger
from ..common.utils import append_jsonl, git_sha, json_write, now_iso, sha256_file, short_hash

PAGE_MARK_RE = re.compile(r"<!--\s*page:\s*\d+\s*-->")


@dataclass
class Asset:
    """一条资产台账记录（字段与 MySQL documents 表一一对应）。"""

    doc_id: str
    path: str
    category: str
    fmt: str
    size: int
    sha256: str
    pages: int
    commit_sha: str
    parsed_at: str
    parse_status: str = "PENDING"
    note: str = ""
    children: List[str] = field(default_factory=list)

    def to_row(self) -> Dict:
        return {
            "doc_id": self.doc_id, "path": self.path, "category": self.category,
            "fmt": self.fmt, "size": self.size, "sha256": self.sha256,
            "pages": self.pages, "commit_sha": self.commit_sha,
            "parsed_at": self.parsed_at, "parse_status": self.parse_status,
            "note": self.note,
        }


class AssetInventory:
    """资产盘点器：扫描 → 统计 → 三层存储 → manifest。"""

    def __init__(
        self,
        kb_dir: Path = CONFIG.KNOWLEDGE_DIR,
        ledger: SqlLedger | None = None,
        doc_store: DocStore | None = None,
        cache: HotCache | None = None,
    ) -> None:
        self.kb_dir = Path(kb_dir)
        self.ledger = ledger or SqlLedger()
        self.doc_store = doc_store or DocStore()
        self.cache = cache or HotCache()
        self.commit_sha = git_sha(CONFIG.BASE_DIR)
        self.errors: List[Dict] = []

    # ---------------- 扫描 ----------------
    def scan(self) -> List[Asset]:
        assets: List[Asset] = []
        for path in sorted(self.kb_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = str(path.relative_to(self.kb_dir))
            category = rel.split("/", 1)[0] if "/" in rel else "未分类"
            suffix = path.suffix.lower()
            if suffix not in CONFIG.SUPPORTED_SUFFIX:
                asset = self._make_asset(path, rel, category, status="UNSUPPORTED",
                                         note=f"不支持的格式 {suffix}，已登记异常，转人工另存")
                assets.append(asset)
                self.errors.append({
                    "file": rel, "doc_id": asset.doc_id, "error_type": "UNSUPPORTED_FORMAT",
                    "retries": 0, "ts": now_iso(),
                })
                continue
            assets.append(self._make_asset(path, rel, category))
        return assets

    def _make_asset(self, path: Path, rel: str, category: str, status: str = "PENDING",
                    note: str = "") -> Asset:
        suffix = path.suffix.lower()
        text = ""
        if suffix in {".md", ".txt", ".html", ".csv"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
        pages = self._estimate_pages(text) if text else 1
        return Asset(
            doc_id="DOC-" + short_hash(rel + "|" + str(path.stat().st_size)),
            path=rel, category=category, fmt=suffix, size=path.stat().st_size,
            sha256=sha256_file(path), pages=pages, commit_sha=self.commit_sha,
            parsed_at=now_iso(), parse_status=status, note=note,
        )

    @staticmethod
    def _estimate_pages(text: str) -> int:
        """优先使用 ``<!-- page: N -->`` 标记，否则按 40 行估算页数。"""
        marks = len(PAGE_MARK_RE.findall(text))
        if marks:
            return max(1, marks)
        return max(1, math.ceil(len(text.splitlines()) / 40))

    # ---------------- 持久化 ----------------
    def persist(self, assets: List[Asset]) -> Dict:
        for asset in assets:
            self.ledger.upsert("documents", asset.to_row(), pk="doc_id")
            self.doc_store.put("asset_catalog", asset.doc_id, asdict(asset))
        category_counts: Dict[str, int] = {}
        fmt_counts: Dict[str, int] = {}
        for asset in assets:
            category_counts[asset.category] = category_counts.get(asset.category, 0) + 1
            fmt_counts[asset.fmt] = fmt_counts.get(asset.fmt, 0) + 1
        manifest = {
            "generated_at": now_iso(),
            "commit_sha": self.commit_sha,
            "doc_count": len(assets),
            "parseable_count": sum(1 for a in assets if a.parse_status != "UNSUPPORTED"),
            "category_count": len(category_counts),
            "category_counts": category_counts,
            "format_counts": fmt_counts,
            "assets": [asdict(a) for a in assets],
        }
        json_write(CONFIG.STORE_DIR / "asset_manifest.json", manifest)
        self.cache.set("asset_catalog", manifest, ttl_s=CONFIG.CACHE_TTL_S)
        self.cache.persist_snapshot()
        if self.errors:
            append_jsonl(CONFIG.STORE_DIR / "parse_errors.jsonl", self.errors)
        json_write(CONFIG.STORE_DIR / "storage_meta.json", self.storage_meta())
        return manifest

    def storage_meta(self) -> Dict:
        return {
            "mysql": self.ledger.backend, "mongodb": self.doc_store.backend,
            "redis": self.cache.backend,
            "note": "未部署真实服务时使用同语义本地适配器，降级事实显式标注",
        }

    def run(self) -> Dict:
        return self.persist(self.scan())

    # ---------------- 溯源 ----------------
    def trace(self, doc_id: str) -> Dict:
        """按资产 ID 反查源文件、SHA-256 与 Commit SHA。"""
        rows = self.ledger.query("SELECT * FROM documents WHERE doc_id=?", (doc_id,))
        if not rows:
            cached = self.cache.get("asset_catalog") or {}
            rows = [a for a in cached.get("assets", []) if a["doc_id"] == doc_id]
        return rows[0] if rows else {}
