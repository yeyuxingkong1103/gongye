# -*- coding: utf-8 -*-
"""API 业务服务层：把资产、知识、检索、图谱能力封装为可测试方法。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from ..common.cache import HotCache
from ..common.config import CONFIG
from ..common.document_store import DocStore
from ..common.embedding import build_embedder
from ..common.storage import SqlLedger
from ..common.utils import json_read, read_jsonl
from ..graph.kg import KnowledgeGraph
from ..index.vector_store import VectorStore


class KnowledgeService:
    """服务门面（API / 测试共用）。"""

    def __init__(self) -> None:
        self.ledger = SqlLedger()
        self.doc_store = DocStore()
        self.cache = HotCache()
        self._graph: KnowledgeGraph | None = None
        self._vectors: VectorStore | None = None
        self._query_cache: Dict[str, object] = {}

    # ---------------- 资产 ----------------
    def manifest(self) -> Dict:
        return json_read(CONFIG.STORE_DIR / "asset_manifest.json", {})

    def assets(self, category: str = "", limit: int = 100) -> List[Dict]:
        rows = self.ledger.query("SELECT * FROM documents ORDER BY category, path")
        if category:
            rows = [r for r in rows if r["category"] == category]
        return rows[:limit]

    def trace(self, doc_id: str) -> Dict:
        rows = self.ledger.query("SELECT * FROM documents WHERE doc_id=?", (doc_id,))
        if rows:
            return rows[0]
        return self.doc_store.get("asset_catalog", doc_id) or {}

    # ---------------- 知识 ----------------
    def knowledge(self, fault_code: str = "", component: str = "", limit: int = 50) -> List[Dict]:
        rows = read_jsonl(CONFIG.INDEX_DIR / "knowledge_items.jsonl")
        if fault_code:
            rows = [r for r in rows if (r.get("fault_code") or "").upper() == fault_code.upper()]
        if component:
            rows = [r for r in rows if component in str(r.get("component_name") or "")]
        return rows[:limit]

    def review_queue(self, limit: int = 100) -> List[Dict]:
        return read_jsonl(CONFIG.INDEX_DIR / "review_conclusions.json")[:limit]

    def search(self, query: str, top_k: int = 3, entity_id: str = "") -> List[Dict]:
        if self._vectors is None:
            self._vectors = VectorStore("anchor")
            self._vectors.load()
        # 查询向量缓存：工业现场重复提问率高，可显著降低 CPU 推理开销
        vector = self._query_cache.get(query)
        if vector is None:
            vector = build_embedder().encode_one(query, is_query=True)
            if len(self._query_cache) < 256:
                self._query_cache[query] = vector
        hits = self._vectors.search(vector, top_k=top_k, entity_id=entity_id or None)
        return [{k: h.get(k) for k in
                 ("chunk_id", "text", "source", "section", "entity_id", "memory_type",
                  "fault_codes", "spare_part_no", "score")} for h in hits]

    # ---------------- 图谱 ----------------
    @property
    def graph(self) -> KnowledgeGraph:
        if self._graph is None:
            kg = KnowledgeGraph()
            data = json_read(CONFIG.GRAPH_DIR / "graph.json", {})
            if data:
                import networkx as nx

                kg.g = nx.node_link_graph(data, directed=True, multigraph=True, edges="links")
            self._graph = kg
        return self._graph

    def graph_fault(self, code: str) -> Dict:
        return self.graph.fault_facts(code)

    def graph_component(self, component: str) -> Dict:
        return self.graph.component_faults(component)

    # ---------------- 指标 ----------------
    def metrics(self) -> Dict:
        manifest = self.manifest()
        parse_perf = json_read(CONFIG.STORE_DIR / "parse_perf.json", {})
        knowledge = json_read(CONFIG.INDEX_DIR / "knowledge_summary.json", {})
        multimodal = json_read(CONFIG.INDEX_DIR / "multimodal_result.json", {})
        evaluation = json_read(CONFIG.EVAL_DIR / "chunking_eval.json", {})
        graph = json_read(CONFIG.GRAPH_DIR / "graph_summary.json", {})
        return {
            "assets": {"doc_count": manifest.get("doc_count", 0),
                       "categories": manifest.get("category_count", 0),
                       "parseable": manifest.get("parseable_count", 0)},
            "parse": {"speedup": parse_perf.get("speedup"),
                      "serial_s": parse_perf.get("serial_total_s"),
                      "concurrent_s": parse_perf.get("concurrent_total_s"),
                      "errors": parse_perf.get("parse_error_records")},
            "multimodal": {"accuracy": (multimodal.get("drawing", {}).get("evaluation", {}) or {}).get("accuracy"),
                           "review": len((multimodal.get("review", {}) or {}).get("drawing_review", []))},
            "knowledge": {"items": knowledge.get("item_count"),
                          "needs_review": knowledge.get("needs_review")},
            "chunking": {k: v.get("hit3") for k, v in (evaluation.get("results") or {}).items()},
            "graph": {"nodes": graph.get("nodes"), "edges": graph.get("edges")},
            "storage": json_read(CONFIG.STORE_DIR / "storage_meta.json", {}),
        }

    def snapshot(self, tag: str = "manual") -> Dict:
        store = VectorStore("anchor")
        store.load()
        path = store.snapshot(tag)
        return {"snapshot": str(Path(path).relative_to(CONFIG.BASE_DIR)), "count": store.count(),
                "config_version": CONFIG.config_version()}
