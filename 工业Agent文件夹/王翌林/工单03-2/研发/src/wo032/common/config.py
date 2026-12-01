# -*- coding: utf-8 -*-
"""工单03-2 全局配置：路径、模型、存储与检索实验配置加载。

设计原则
--------
1. 检索超参不写死在代码里，而是放在 ``configs/retrieval/*.yaml``；配置文本的
   SHA-1 前 8 位构成 ``config_version``，与评测结果、Commit SHA 一起入库，
   保证"给定 commit + 配置即可复现该次实验"。
2. MySQL/MongoDB/Redis/Neo4j 通过环境变量接入；本机未部署时使用同语义本地
   适配器（JSONL / 内存 TTL / NetworkX），并在 ``storage_meta.json`` 显式披露。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Dict

import yaml


class Config:
    """集中式只读配置（进程启动时确定）。"""

    # ---------------- 目录 ----------------
    BASE_DIR: Path = Path(__file__).resolve().parents[4]
    DATA_DIR: Path = BASE_DIR / "data"
    INPUT_DIR: Path = BASE_DIR / "研发" / "资产" / "inputs"
    EVAL_DIR: Path = BASE_DIR / "优化" / "data" / "eval"
    INDEX_DIR: Path = DATA_DIR / "index"
    STORE_DIR: Path = DATA_DIR / "store"
    GRAPH_DIR: Path = DATA_DIR / "graph"
    LOG_DIR: Path = BASE_DIR / "logs"
    DOC_DIR: Path = BASE_DIR / "测试" / "docs"
    CONFIG_DIR: Path = BASE_DIR / "部署" / "configs" / "retrieval"

    # ---------------- 数据文件 ----------------
    CHUNKS = {
        "fixed": INPUT_DIR / "chunks_fixed.jsonl",
        "anchor": INPUT_DIR / "chunks_anchor.jsonl",
    }
    VECTORS = {
        "fixed": INPUT_DIR / "vectors_fixed.npz",
        "anchor": INPUT_DIR / "vectors_anchor.npz",
    }
    GOLDEN_SET: Path = BASE_DIR / "测试" / "data" / "inputs" / "golden_qa_v1.jsonl"
    GRAPH_FILE: Path = GRAPH_DIR / "graph.json"

    # ---------------- 向量化 ----------------
    EMBED_MODEL: str = os.getenv(
        "WO32_EMBED_MODEL",
        "/home/dabaie/models/bge-large-zh-v1.5"
        if Path("/home/dabaie/models/bge-large-zh-v1.5").exists()
        else "BAAI/bge-large-zh-v1.5",
    )
    EMBED_DIM: int = 1024
    EMBED_BATCH: int = int(os.getenv("WO32_EMBED_BATCH", "24"))
    EMBED_BACKEND: str = os.getenv("WO32_EMBED_BACKEND", "auto")
    BGE_QUERY_INSTRUCTION: str = "为这个句子生成表示以用于检索相关文章："

    # ---------------- 精排 ----------------
    RERANKER_MODEL: str = os.getenv(
        "WO32_RERANKER_MODEL",
        "/home/dabaie/models/bge-reranker-v2-m3"
        if Path("/home/dabaie/models/bge-reranker-v2-m3").exists()
        else "BAAI/bge-reranker-v2-m3",
    )
    RERANK_BACKEND: str = os.getenv("WO32_RERANK_BACKEND", "auto")  # auto/bge/lexical/off
    RERANK_TIMEOUT_S: float = float(os.getenv("WO32_RERANK_TIMEOUT", "3.0"))
    RERANK_RETRY: int = int(os.getenv("WO32_RERANK_RETRY", "2"))
    RERANK_BATCH: int = int(os.getenv("WO32_RERANK_BATCH", "8"))
    TORCH_THREADS: int = int(os.getenv("WO32_TORCH_THREADS",
                                       str(min(16, os.cpu_count() or 8))))
    RERANK_MAX_LENGTH: int = int(os.getenv("WO32_RERANK_MAX_LENGTH", "384"))

    # ---------------- 改写 ----------------
    REWRITE_CONCURRENCY: int = int(os.getenv("WO32_REWRITE_CONCURRENCY", "8"))

    # ---------------- 存储 ----------------
    MONGO_URI: str = os.getenv("WO32_MONGO_URI", "")
    MONGO_DB: str = os.getenv("WO32_MONGO_DB", "wo032_retrieval")
    REDIS_URL: str = os.getenv("WO32_REDIS_URL", "")
    NEO4J_URI: str = os.getenv("WO32_NEO4J_URI", "")
    CACHE_TTL_S: int = int(os.getenv("WO32_CACHE_TTL", "3600"))
    STORAGE_META: Path = STORE_DIR / "storage_meta.json"

    # ---------------- 成本估算（元 / 千 Token，可配置） ----------------
    COST_PER_1K = {
        "rewrite_input": 0.0010,
        "rewrite_output": 0.0020,
        "embedding": 0.0005,
        "rerank": 0.0008,
    }

    @classmethod
    def ensure_dirs(cls) -> None:
        for d in (cls.DATA_DIR, cls.EVAL_DIR, cls.INDEX_DIR, cls.STORE_DIR,
                  cls.GRAPH_DIR, cls.LOG_DIR, cls.DOC_DIR, cls.STORE_DIR / "mongo_eval"):
            d.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
CONFIG.ensure_dirs()

_RETRIEVAL_CACHE: Dict[str, Dict] = {}


def load_retrieval_config(name: str = "hybrid") -> Dict:
    """读取 ``configs/retrieval/<name>.yaml``，并计算配置版本号。

    配置版本号 = ``wo032-v1.0-<name>-<sha1(yaml)[:8]``；检索缓存键包含该版本号，
    因此任何超参调整都会自动使旧缓存失效。
    """
    if name in _RETRIEVAL_CACHE:
        return _RETRIEVAL_CACHE[name]
    path = CONFIG.CONFIG_DIR / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"检索配置不存在: {path}")
    text = path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    cfg["config_name"] = name
    cfg["config_version"] = f"wo032-v1.0-{name}-{digest}"
    cfg["config_path"] = str(path)
    _RETRIEVAL_CACHE[name] = cfg
    return cfg
