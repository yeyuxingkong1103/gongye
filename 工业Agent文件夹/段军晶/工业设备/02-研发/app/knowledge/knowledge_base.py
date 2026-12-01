# -*- coding: utf-8 -*-
"""
知识库构建与访问总控（KnowledgeBase）
--------------------------------------
一次构建完成：资产盘点 → 结构解析 → 三套分块 → 知识抽取 → 图谱构建 → 向量/BM25 索引。
启动时若索引不存在则自动构建，保证"克隆即可运行"；构建结果带版本号与快照，可回滚。
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import JsonDocumentStore, JsonLite, SnapshotManager, SqliteMainStore
from app.knowledge.chunker import Chunk, ChunkPipeline
from app.knowledge.extractor import KnowledgeExtractor
from app.knowledge.graph_store import GraphQueryHelper, LocalGraphStore
from app.knowledge.parser import KnowledgeIngestor
from app.knowledge.vector_store import Bm25Index, LocalVectorStore

STRATEGIES = ("fixed", "anchor", "parent_child")


class KnowledgeBase:
    """知识库单例：统一持有切片、案例、备件、安全规则、图谱与三类索引。"""

    _instance: Optional["KnowledgeBase"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self.settings = get_settings()
        self.meta_path = self.settings.index_dir / "kb_meta.json"
        self.stores: Dict[str, LocalVectorStore] = {}
        self.bm25: Dict[str, Bm25Index] = {}
        self.chunk_sets: Dict[str, List[Dict[str, Any]]] = {}
        self.graph = LocalGraphStore()
        self.graph_helper = GraphQueryHelper(self.graph)
        self.sql_store = SqliteMainStore()
        self.doc_store = JsonDocumentStore()
        self.snapshot = SnapshotManager()
        self.cases: List[Dict[str, Any]] = []
        self.spares: List[Dict[str, Any]] = []
        self.safety_rules: List[Dict[str, Any]] = []
        self.inspections: List[Dict[str, Any]] = []
        self.documents: List[Dict[str, Any]] = []
        self.meta: Dict[str, Any] = {}
        self.ready = False

    # ------------------------------------------------------------------
    # 单例
    # ------------------------------------------------------------------
    @classmethod
    def get(cls) -> "KnowledgeBase":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = KnowledgeBase()
        return cls._instance

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def ensure_ready(self, force: bool = False) -> Dict[str, Any]:
        """确保知识库可用：优先读缓存元数据，缺失时触发完整构建。"""
        if self.ready and not force:
            return self.meta
        if self.meta_path.exists() and not force:
            try:
                self._load_from_disk()
                self.ready = True
                return self.meta
            except Exception:
                pass
        return self.build()

    def build(self, snapshot: bool = True) -> Dict[str, Any]:
        started = time.perf_counter()
        ingestor = KnowledgeIngestor()
        ingest = ingestor.run()
        docs = ingest["docs"]
        chunks = ChunkPipeline().build(docs)
        extracted = KnowledgeExtractor().run(docs)

        self.documents = [{
            "asset_id": d["asset_id"], "file_name": d["file_name"], "category": d["category"],
            "source_path": d["source_path"], "section_count": d["section_count"],
            "char_count": d["char_count"], "schematics": len(d["schematics"]),
            "commit_sha": d["commit_sha"], "source_hash": d["source_hash"],
        } for d in docs]
        self.cases = extracted["cases"]
        self.spares = extracted["spares"]
        self.safety_rules = extracted["safety_rules"]
        self.inspections = extracted["inspections"]

        # 图谱：五元组 + Cypher 导出
        graph_stats = self.graph.build(extracted["triples"])
        cypher_path = self.graph.export_cypher(extracted["cypher"])

        # 三套向量索引 + BM25
        self.stores, self.bm25, self.chunk_sets = {}, {}, {}
        for strategy in STRATEGIES:
            chunk_objs: List[Chunk] = chunks[strategy]
            payload = [c.to_dict() for c in ChunkPipeline.dedupe(chunk_objs)]
            store = LocalVectorStore(strategy)
            store.upsert(payload)
            bm25 = Bm25Index()
            bm25.build(payload)
            self.stores[strategy] = store
            self.bm25[strategy] = bm25
            self.chunk_sets[strategy] = payload

        elapsed = time.perf_counter() - started
        self.meta = {
            "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "build_elapsed_s": round(elapsed, 2),
            "knowledge_version": self.settings.retrieval_config_version,
            "commit_sha": self.settings.commit_sha,
            "asset_summary": ingest["summary"],
            "chunk_stats": chunks["stats"],
            "extraction_stats": extracted["stats"],
            "cleaning": extracted["cleaning"],
            "review_queue": extracted["review_queue"],
            "graph_stats": graph_stats,
            "cypher_path": str(cypher_path),
            "documents": self.documents,
            "spares": self.spares,
            "safety_rules": self.safety_rules,
            "inspections": self.inspections,
            "cases": [{"case_id": c["case_id"], "title": c["title"], "category": c["category"],
                        "fault_codes": c["fault_codes"], "needs_review": c["needs_review"]}
                       for c in self.cases],
            "index_stats": {s: self.stores[s].stats() for s in STRATEGIES},
        }
        JsonLite.write(self.meta_path, self.meta)
        JsonLite.write(self.settings.graph_dir / "stats.json", graph_stats)
        self.doc_store.replace_all("knowledge_cases", self.cases)
        self.doc_store.replace_all("spare_catalog", self.spares)
        self.doc_store.replace_all("safety_rules", self.safety_rules)
        self.ready = True

        if snapshot:
            self.snapshot.create("kb", {
                "meta": self.meta,
                "chunks": {s: self.chunk_sets[s] for s in STRATEGIES},
                "graph": {"nodes": list(self.graph.nodes.values()), "edges": self.graph.edges},
            })
        return self.meta

    def _load_from_disk(self) -> None:
        self.meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        for strategy in STRATEGIES:
            self.stores[strategy] = LocalVectorStore(strategy)
            self.bm25[strategy] = Bm25Index()
            self.bm25[strategy].build(self.stores[strategy].chunks)
            self.chunk_sets[strategy] = self.stores[strategy].chunks
        self.cases = JsonLite.read_jsonl(self.doc_store._coll_path("knowledge_cases"))
        self.spares = JsonLite.read_jsonl(self.doc_store._coll_path("spare_catalog"))
        self.safety_rules = JsonLite.read_jsonl(self.doc_store._coll_path("safety_rules"))
        self.inspections = self.meta.get("inspections", [])
        self.documents = self.meta.get("documents", [])
        self.graph._load()

    # ------------------------------------------------------------------
    # 访问
    # ------------------------------------------------------------------
    def search(self, query: str, strategy: str = "anchor", top_k: int = 20,
               route: str = "dense", filters: Optional[Dict[str, Any]] = None):
        strategy = strategy if strategy in self.stores else "anchor"
        if route == "bm25":
            hits = self.bm25[strategy].search(query, top_k, filters)
        else:
            hits = self.stores[strategy].search(query, top_k, filters)
        if strategy == "parent_child":
            hits = self._expand_parent_child(hits, top_k)
        return hits

    def _expand_parent_child(self, hits: List[Any], top_k: int = 20) -> List[Any]:
        """命中 child 时回填 Parent 全文并按 Parent 去重，保证证据上下文完整。"""
        parents = {c["chunk_id"]: c for c in self.chunk_sets.get("parent_child", [])
                   if c.get("chunk_type") == "parent"}
        expanded, seen = [], set()
        for hit in hits:
            chunk = hit.chunk
            parent_id = chunk.get("parent_id") or chunk.get("chunk_id")
            if parent_id in seen:
                continue
            seen.add(parent_id)
            parent = parents.get(parent_id)
            if parent and chunk.get("chunk_type") == "child":
                merged = dict(chunk)
                merged["content"] = parent["content"]
                merged["char_len"] = len(parent["content"])
                merged["expanded_from"] = chunk["chunk_id"]
                merged["metadata"] = {**parent.get("metadata", {}), "chunk_role": "parent_expanded"}
                hit = type(hit)(chunk=merged, score=hit.score, rank=hit.rank, route=hit.route)
            expanded.append(hit)
        for idx, hit in enumerate(expanded, start=1):
            hit.rank = idx
        return expanded[:max(3, top_k)]

    def get_chunk(self, chunk_id: str, strategy: str = "anchor") -> Optional[Dict[str, Any]]:
        for chunk in self.stores.get(strategy, LocalVectorStore(strategy)).chunks:
            if chunk["chunk_id"] == chunk_id:
                return chunk
        return None

    def find_case(self, fault_code: str = "", title_keyword: str = "") -> Optional[Dict[str, Any]]:
        for case in self.cases:
            if fault_code and fault_code.upper() in [c.upper() for c in case["fault_codes"]]:
                return case
            if title_keyword and title_keyword in case["title"]:
                return case
        return None

    def find_spare(self, part_no: str = "", keyword: str = "") -> Optional[Dict[str, Any]]:
        for part in self.spares:
            if part_no and part["part_no"].lower() == part_no.lower():
                return part
            if keyword and keyword in f"{part['name']}{part['model']}":
                return part
        return None

    def thresholds(self) -> Dict[str, Dict[str, Any]]:
        """返回可用于 SCADA 交叉校验的阈值字典。"""
        mapping: Dict[str, Dict[str, Any]] = {}
        for item in self.inspections:
            if item.get("threshold"):
                mapping[item["threshold"]["metric"]] = {**item["threshold"],
                                                        "inspection_id": item["inspection_id"]}
        return mapping

    def stats(self) -> Dict[str, Any]:
        return {
            "ready": self.ready,
            "documents": len(self.documents),
            "cases": len(self.cases), "spares": len(self.spares),
            "safety_rules": len(self.safety_rules), "inspections": len(self.inspections),
            "chunk_stats": self.meta.get("chunk_stats", {}),
            "graph": self.graph.stats(),
            "index": {s: self.stores[s].stats() for s in self.stores},
            "build_elapsed_s": self.meta.get("build_elapsed_s"),
            "built_at": self.meta.get("built_at"),
        }

    def reset(self) -> None:
        """清空内存与索引文件（测试用）。"""
        for strategy in STRATEGIES:
            for path in (self.settings.index_dir / strategy).glob("*"):
                path.unlink(missing_ok=True)
        self.meta_path.unlink(missing_ok=True)
        self.stores, self.bm25, self.chunk_sets = {}, {}, {}
        self.graph = LocalGraphStore()
        self.graph.nodes, self.graph.edges = {}, []
        self.graph.save()
        self.ready = False
