# -*- coding: utf-8 -*-
"""全局配置：检索参数、并发、缓存、Token 与部署开关。"""
import os
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("RAG_DATA_DIR", CODE_DIR / "data"))
KB_DIR = DATA_DIR / "kb"                       # 来自 03-1 的知识快照
OUT_DIR = DATA_DIR / "output"                  # 评测、badcase、指标
LOG_DIR = DATA_DIR / "logs"
CACHE_PATH = DATA_DIR / "cache" / "query_cache.json"

# 检索
DENSE_TOP_K = int(os.getenv("RAG_DENSE_TOP_K", "30"))
BM25_TOP_K = int(os.getenv("RAG_BM25_TOP_K", "30"))
FUSION_TOP_K = int(os.getenv("RAG_FUSION_TOP_K", "20"))
FINAL_TOP_K = int(os.getenv("RAG_FINAL_TOP_K", "3"))
RRF_K = int(os.getenv("RAG_RRF_K", "60"))       # RRF 平滑常数，业界常用 60
GRAPH_WEIGHT = float(os.getenv("RAG_GRAPH_WEIGHT", "0.18"))
RERANK_WEIGHTS = {
    "dense": 0.17, "bm25": 0.18, "exact": 0.15, "graph": 0.07,
    "section": 0.03, "authority": 0.20, "item_align": 0.20,
}

# 并发与超时
RETRIEVAL_CONCURRENCY = int(os.getenv("RAG_RETRIEVAL_CONCURRENCY", "4"))
REWRITE_TIMEOUT = float(os.getenv("RAG_REWRITE_TIMEOUT", "0.25"))  # 改写超时 250ms
LLM_TIMEOUT = float(os.getenv("RAG_LLM_TIMEOUT", "0.20"))          # LLM 支路 200ms

# 缓存
CACHE_TTL = int(os.getenv("RAG_CACHE_TTL", "600"))
CACHE_MAX = int(os.getenv("RAG_CACHE_MAX", "2000"))
REDIS_URL = os.getenv("RAG_REDIS_URL", "")

# 向量
EMBEDDING_BACKEND = os.getenv("RAG_EMBEDDING_BACKEND", "hash")
EMBEDDING_MODEL = os.getenv("RAG_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
EMBEDDING_DIM = int(os.getenv("RAG_EMBEDDING_DIM", "1024"))

# Token 计量（中文按字、英文/数字按词，近似 tokenizer）
TOKEN_BASE_PROMPT = 420        # 基线：系统提示 + 黑话词典 + 诊断模板
TOKEN_ENHANCED_PROMPT = 360    # 增强：精简模板 + 引用格式约束
LLM_REWRITE_PROMPT = 180       # 每次 LLM 改写消耗的提示词 token
LLM_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")

# 业务目标
TARGET_HIT3 = float(os.getenv("RAG_TARGET_HIT3", "91.7"))
TARGET_TOKEN_REDUCTION = float(os.getenv("RAG_TARGET_TOKEN_REDUCTION", "15"))
TARGET_REWRITE_ACC = float(os.getenv("RAG_TARGET_REWRITE_ACC", "90"))
TARGET_CACHE_HIT = float(os.getenv("RAG_TARGET_CACHE_HIT", "30"))
TARGET_P95_MS = float(os.getenv("RAG_TARGET_P95_MS", "800"))
TARGET_REWRITE_LATENCY_MS = float(os.getenv("RAG_TARGET_REWRITE_LATENCY_MS", "250"))

VERSION_TAG = "v0.2-03-2"
SOURCE_TAG = "v0.1-03-1"


def ensure_dirs() -> None:
    """创建输出目录。"""
    for path in (OUT_DIR, LOG_DIR, DATA_DIR / "cache"):
        path.mkdir(parents=True, exist_ok=True)
