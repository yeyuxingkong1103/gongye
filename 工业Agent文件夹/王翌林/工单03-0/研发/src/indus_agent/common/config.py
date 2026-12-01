# -*- coding: utf-8 -*-
"""工单03-0 全局配置。

设计原则：
1. 所有可调参数集中在本文件，便于"配置版本号"绑定实验与缓存失效；
2. 支持环境变量覆盖，默认值面向本机离线教学环境（bge 本地模型、Mock 业务系统）；
3. 真实系统（MySQL/MongoDB/Redis/Neo4j/SCADA）均通过适配器接入，缺省降级为
   本地文件/SQLite，降级事实会在运行时元数据中显式标注，绝不伪装成真实系统。
"""
from __future__ import annotations

import os
from pathlib import Path


class Config:
    """集中式只读配置。实例属性在进程启动时确定。"""

    # ---------------- 目录 ----------------
    BASE_DIR: Path = Path(__file__).resolve().parents[4]
    DATA_DIR: Path = BASE_DIR / "data"
    # 只读输入与测试标签分离；数据库、索引、快照仍以原data目录保持状态连续。
    ASSET_DIR: Path = BASE_DIR / "研发" / "资产"
    RAW_DIR: Path = ASSET_DIR / "raw"
    TEST_DATA_DIR: Path = BASE_DIR / "测试" / "data" / "eval"
    KNOWLEDGE_DIR: Path = ASSET_DIR / "knowledge"
    DICT_FILE: Path = BASE_DIR / "研发" / "资产" / "dictionary" / "jargon_dict_v1.json"
    INTEGRATION_DIR: Path = BASE_DIR / "研发" / "资产" / "integration"
    EVAL_DIR: Path = BASE_DIR / "优化" / "data" / "eval"
    GRAPH_DIR: Path = DATA_DIR / "graph"
    INDEX_DIR: Path = DATA_DIR / "index"
    STORE_DIR: Path = DATA_DIR / "store"
    SNAPSHOT_DIR: Path = DATA_DIR / "snapshots"

    # ---------------- 向量化 ----------------
    EMBED_MODEL: str = os.getenv(
        "WO3_EMBED_MODEL",
        "/home/dabaie/models/bge-large-zh-v1.5"
        if Path("/home/dabaie/models/bge-large-zh-v1.5").exists()
        else "BAAI/bge-large-zh-v1.5",
    )
    EMBED_DIM: int = 1024
    EMBED_BATCH: int = 32
    EMBED_BACKEND: str = os.getenv("WO3_EMBED_BACKEND", "bge")  # bge / hash
    BGE_QUERY_INSTRUCTION: str = "为这个句子生成表示以用于检索相关文章："

    # ---------------- 切块 ----------------
    FIXED_CHUNK_SIZE: int = 500
    FIXED_CHUNK_OVERLAP: int = 50
    CHUNK_VERSION: str = "v1.0"

    # ---------------- 检索 ----------------
    DENSE_TOP_K: int = int(os.getenv("WO3_DENSE_TOPK", "40"))
    BM25_TOP_K: int = int(os.getenv("WO3_BM25_TOPK", "40"))
    RRF_K: int = int(os.getenv("WO3_RRF_K", "60"))
    FINAL_TOP_K: int = 3
    RERANK_CANDIDATES: int = int(os.getenv("WO3_RERANK_CANDIDATES", "40"))
    BM25_CODE_BOOST: float = 3.0
    RERANK_TIMEOUT_S: float = 3.0
    RERANK_RETRY: int = 2
    RERANK_MODEL: str = os.getenv("WO3_RERANK_MODEL", "/home/dabaie/models/bge-reranker-base")
    RETRIEVAL_CONFIG_VERSION: str = "ret-v1.1"
    CACHE_TTL_S: int = int(os.getenv("WO3_CACHE_TTL", "3600"))

    # ---------------- Agent ----------------
    MAX_STEPS: int = 20
    MAX_TOOL_CALLS: int = 15
    MAX_HANDOFF: int = 8
    CONFIDENCE_THRESHOLD: float = 0.75          # <0.75 必须人工审核
    HIGH_RISK_VOLTAGE: int = 1000               # >=1000V 视为高压作业
    SESSION_TTL_S: int = 1800

    # ---------------- 外部系统 ----------------
    SCADA_BASE_URL: str = os.getenv("WO3_SCADA_BASE_URL", "http://127.0.0.1:8080/Scada-LTS")
    SCADA_USER: str = os.getenv("WO3_SCADA_USER", "admin")
    SCADA_PASSWORD: str = os.getenv("WO3_SCADA_PASSWORD", "admin")
    SCADA_TIMEOUT_S: float = float(os.getenv("WO3_SCADA_TIMEOUT", "5"))
    SCADA_RETRY: int = 2
    SCADA_MODE: str = os.getenv("WO3_SCADA_MODE", "auto")  # auto / real / mock
    ERP_TIMEOUT_S: float = float(os.getenv("WO3_ERP_TIMEOUT", "3"))
    ERP_RETRY: int = 2
    EAM_TIMEOUT_S: float = float(os.getenv("WO3_EAM_TIMEOUT", "3"))

    # ---------------- 评测 ----------------
    GOLDEN_SET: Path = BASE_DIR / "测试" / "data" / "eval" / "golden_qa_v1.jsonl"
    BASELINE_RESULT: Path = EVAL_DIR / "wo02_baseline_results.json"
    ACCEPTANCE_RESULT: Path = TEST_DATA_DIR / "acceptance_result.json"
    TARGET_HIT3: float = 0.917
    TARGET_DIAG_ACC: float = 0.90

    # ---------------- 版本 ----------------
    @classmethod
    def config_version(cls) -> str:
        """检索缓存键使用的配置版本号；任一影响召回的参数变化都应升级。"""
        return f"{cls.RETRIEVAL_CONFIG_VERSION}-{cls.CHUNK_VERSION}-k{cls.RRF_K}-b{cls.BM25_CODE_BOOST}"

    @classmethod
    def ensure_dirs(cls) -> None:
        for d in (
            cls.DATA_DIR, cls.KNOWLEDGE_DIR, cls.EVAL_DIR, cls.GRAPH_DIR,
            cls.INDEX_DIR, cls.STORE_DIR, cls.SNAPSHOT_DIR,
        ):
            d.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
