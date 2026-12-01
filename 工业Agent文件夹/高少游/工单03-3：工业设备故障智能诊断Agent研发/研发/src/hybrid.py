# -*- coding: utf-8 -*-
"""混合检索：路由 + Dense/BM25 + RRF + 父块聚合（封装共享引擎）。"""
from src.rag.retrieval import HybridRetriever


class HybridSearch:
    def __init__(self, chunks, use_parent=True, reranker=None):
        self.engine = HybridRetriever(chunks, use_parent=use_parent, reranker=reranker)

    def search(self, query, k=3, rerank=False):
        return self.engine.search(query, k, rerank=rerank)

    @property
    def reranker(self):
        return self.engine.reranker
