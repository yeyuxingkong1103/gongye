# -*- coding: utf-8 -*-
"""
mvp_rag —— 工单02 最小闭环（通用 RAG 基线）核心包
=================================================
模块划分：
    config        全局参数（chunk 500/50、Top-3、1024 维、HNSW 余弦）
    loader        通用文本加载（不做版面分析）
    chunker       递归字符切块（无语义锚点，故意保留缺陷）
    embedder      向量化（bge / tfidf_svd / hashing 三种后端，统一 1024 维）
    vector_store  HNSW + 余弦检索
    generator     简单 Prompt + 生成（API / 离线模板）
    pipeline      全链路编排与白盒留痕
    token_utils   Token 估算与计时
"""
from .config import SETTINGS
from .pipeline import MvpPipeline, QueryResult

__all__ = ["SETTINGS", "MvpPipeline", "QueryResult"]
__version__ = "1.0.0"
