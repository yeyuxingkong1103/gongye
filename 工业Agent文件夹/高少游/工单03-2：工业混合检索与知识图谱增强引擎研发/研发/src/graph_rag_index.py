# -*- coding: utf-8 -*-
"""离线图谱索引：从知识库抽取五元组并建索引（供 GraphRAG 使用）。"""
from pathlib import Path
from rag.kb import load_docs
from src.rag.extractor import extract_triples, stats
from src.rag.graph_builder import build_index, expand as _expand

ROOT = Path(__file__).resolve().parents[1]
_triples = None


class _Index:
    def __init__(self):
        global _triples
        if _triples is None:
            _triples = extract_triples(load_docs(ROOT / "data" / "knowledge_base"))
        self.idx = build_index(_triples)

    def expand(self, entity, hops=2, min_conf=0.6):
        return _expand(self.idx, entity, hops=hops, min_conf=min_conf)

    def stats(self):
        return stats(_triples)


INDEX = _Index()
