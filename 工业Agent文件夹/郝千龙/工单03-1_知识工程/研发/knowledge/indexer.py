# -*- coding: utf-8 -*-
"""知识库构建流水线：解析 -> 三方案切块 -> 向量化 -> 建索引 -> 落盘清单。

一次运行同时产出：
* ``storage/index/{fixed|anchor|parent_child}`` 三套向量索引（用于 Hit@3 对比）；
* ``storage/index/manifest.json`` 构建清单（文件数/块数/后端/耗时/Commit）；
* ``storage/parsed_blocks.jsonl`` 结构化解析产物（MongoDB 降级集合）。

注意：三种方案共用同一份解析块，仅切块策略不同，保证对比实验控制变量。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict

from src.core.config import get_settings
from src.core.storage import JSONDocStore, SQLiteStore
from src.knowledge.chunker import build_all_schemes
from src.knowledge.embedder import Embedder
from src.knowledge.parser import IndustrialDocParser
from src.knowledge.vector_store import VectorStore


class KnowledgeIndexer:
    """知识库构建器（面向对象封装，一次构建、三种索引）。"""

    def __init__(self, config_path: str | None = None) -> None:
        self.settings = get_settings(config_path)
        self.paths = self.settings.paths
        self.db = SQLiteStore(self.paths["storage_dir"] / "metadata.db")
        self.doc_store = JSONDocStore(self.paths["storage_dir"] / "mongo")
        self.parser = IndustrialDocParser(
            knowledge_dir=self.paths["knowledge_dir"],
            asset_store=self.db,
            log_dir=self.paths["log_dir"],
            max_concurrency=8,
        )

    # ------------------------------------------------------------------
    def build(self) -> Dict[str, Any]:
        t0 = time.perf_counter()
        # 1) 资产盘点 + 并发解析
        parse_out = self.parser.parse_all()
        assets = parse_out["assets"]
        blocks_map = parse_out["blocks"]

        # 2) 组装文档字典（保留全文，供固定切块使用）
        docs: Dict[str, Dict] = {}
        for asset in assets:
            path = self.paths["knowledge_dir"] / asset.rel_path
            text = path.read_text(encoding="utf-8", errors="ignore")
            blocks = blocks_map.get(asset.asset_id, [])
            docs[asset.asset_id] = {
                "blocks": blocks, "text": text,
                "source": asset.file_name, "title": asset.category,
            }
            # 3) 结构化解析结果落文档库（MongoDB 降级集合）
            self.doc_store.insert("parsed_blocks", {
                "doc_id": asset.asset_id, "file": asset.file_name,
                "sha256": asset.sha256,
                "blocks": [b.to_dict() for b in blocks],
            })

        # 4) 三方案切块
        schemes = build_all_schemes(docs, self.settings.section("chunking"))
        embedder = Embedder(self.settings.section("embedding"),
                            self.paths["index_dir"] / "embedding_cache.npz")

        manifest: Dict[str, Any] = {
            "project_version": self.settings.get("project.version"),
            "commit_sha": self.parser.commit_sha,
            "embedding_backend": embedder.backend,
            "embedding_model": self.settings.get("embedding.model_name"),
            "parse_stats": parse_out["stats"],
            "schemes": {},
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        # 5) 逐方案向量化 + 建索引
        for name, chunks in schemes.items():
            s0 = time.perf_counter()
            vectors = embedder.encode([c.text for c in chunks],
                                      use_query_prefix=False) if chunks else None
            store = VectorStore(self.paths["index_dir"] / name,
                                dim=self.settings.get("embedding.dim", 1024))
            stats = store.build(chunks, vectors) if chunks else {"indexed": 0}
            store.save(meta={"scheme": name, "commit_sha": self.parser.commit_sha,
                             "config_version": self.settings.get("retrieval.config_version")})
            manifest["schemes"][name] = {
                **stats,
                "chunks": len(chunks),
                "build_ms": round((time.perf_counter() - s0) * 1000, 2),
            }
        embedder.save_cache()
        manifest["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        manifest["embedding_cost"] = embedder.cost_report()

        manifest_path = self.paths["index_dir"] / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
        self.doc_store.save_single("build_manifest", manifest)
        return manifest


if __name__ == "__main__":
    result = KnowledgeIndexer().build()
    print(json.dumps(result, ensure_ascii=False, indent=2))
