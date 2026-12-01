# -*- coding: utf-8 -*-
"""MVP 通用 RAG 最小运行闭环。

模块划分：
    loader     通用 Markdown 加载
    chunker    固定字符切块
    embedder   bge 向量化
    vector_store  Qdrant 向量库
    generator  基座模型 / 抽取式生成
    pipeline   端到端流水线
    badcase    Badcase 留痕
    api         HTTP 接口
"""
from .config import CONFIG, Config  # noqa: F401
from .pipeline import RAGPipeline, QueryResult  # noqa: F401
from .vector_store import QdrantStore, SearchHit  # noqa: F401

__all__ = ["Config", "CONFIG", "RAGPipeline", "QueryResult", "QdrantStore", "SearchHit"]
__version__ = "1.0.0"
