# -*- coding: utf-8 -*-
"""工单03-1 全局配置。

设计原则
--------
1. 所有可调参数集中在本模块，实验结论可通过 ``Config.config_version()`` 绑定到
   具体的切块/向量化/解析参数，保证 Hit@3 对比可复现。
2. 真实 MySQL / MongoDB / Redis / Milvus / Neo4j 均通过环境变量接入；未部署时
   自动降级为 SQLite / 文件文档库 / TTL 缓存 / NumPy 向量库，并在
   ``storage_meta.json`` 中显式标注后端，绝不伪装成真实服务。
3. 目录约定：原始知识 docs 在 ``data/knowledge``，中间产物在 ``data/parsed``，
   向量/切块在 ``data/index``，图谱在 ``data/graph``，存储适配产物在 ``data/store``。
"""
from __future__ import annotations

import os
from pathlib import Path


class Config:
    """集中式只读配置（进程启动时确定）。"""

    # ---------------- 目录 ----------------
    BASE_DIR: Path = Path(__file__).resolve().parents[4]
    DATA_DIR: Path = BASE_DIR / "data"
    KNOWLEDGE_DIR: Path = BASE_DIR / "研发" / "资产" / "knowledge"
    RAW_DIR: Path = BASE_DIR / "研发" / "资产" / "raw"
    EVAL_DIR: Path = BASE_DIR / "优化" / "data" / "eval"
    PARSED_DIR: Path = DATA_DIR / "parsed"
    IMAGE_DIR: Path = PARSED_DIR / "images"
    INDEX_DIR: Path = DATA_DIR / "index"
    STORE_DIR: Path = DATA_DIR / "store"
    GRAPH_DIR: Path = DATA_DIR / "graph"
    SNAPSHOT_DIR: Path = DATA_DIR / "snapshots"
    LOG_DIR: Path = BASE_DIR / "logs"
    DOC_DIR: Path = BASE_DIR / "测试" / "docs"

    # ---------------- 资产解析 ----------------
    PARSE_TIMEOUT_S: float = float(os.getenv("WO31_PARSE_TIMEOUT", "120"))
    PARSE_RETRY: int = int(os.getenv("WO31_PARSE_RETRY", "3"))
    PARSE_BACKOFF_S: float = float(os.getenv("WO31_PARSE_BACKOFF", "0.2"))
    PARSE_CONCURRENCY: int = int(os.getenv("WO31_PARSE_CONCURRENCY", "4"))
    # 离线环境无 MinerU 服务，用该时延模拟一次 MinerU 版面解析往返（毫秒级），
    # 仅用于验证 asyncio 并发骨架与加速比，不影响解析结果正确性。
    MINERU_RTT_S: float = float(os.getenv("WO31_MINERU_RTT", "0.18"))
    SUPPORTED_SUFFIX = {
        ".md", ".txt", ".json", ".csv", ".html", ".svg", ".png",
        ".jpg", ".jpeg", ".pdf", ".docx", ".xlsx",
    }

    # ---------------- 向量化 ----------------
    EMBED_MODEL: str = os.getenv(
        "WO31_EMBED_MODEL",
        "/home/dabaie/models/bge-large-zh-v1.5"
        if Path("/home/dabaie/models/bge-large-zh-v1.5").exists()
        else "BAAI/bge-large-zh-v1.5",
    )
    EMBED_DIM: int = 1024
    EMBED_BATCH: int = int(os.getenv("WO31_EMBED_BATCH", "24"))
    EMBED_BACKEND: str = os.getenv("WO31_EMBED_BACKEND", "auto")  # auto / bge / hash
    BGE_QUERY_INSTRUCTION: str = "为这个句子生成表示以用于检索相关文章："

    # ---------------- 切块 ----------------
    FIXED_CHUNK_SIZE: int = 500
    FIXED_CHUNK_OVERLAP: int = 50
    ANCHOR_CHUNK_SIZE: int = 900
    CHILD_CHUNK_SIZE: int = 420
    CHUNK_VERSION: str = "v1.0"
    PIPELINE_VERSION: str = "wo031-v1.0"

    # ---------------- 知识抽取 ----------------
    REVIEW_CONFIDENCE: float = 0.75
    # 统一 Schema 的 14 个业务字段（工单 03-1 任务 3 表格）
    UNIFIED_FIELDS = [
        "device_type", "device_id", "subsystem", "component_id", "component_name",
        "fault_code", "fault_symptom", "root_cause", "repair_action",
        "safety_requirement", "spare_part_no", "source_document",
        "source_section", "source_page",
    ]

    # ---------------- 存储 ----------------
    MYSQL_DSN: str = os.getenv("WO31_MYSQL_DSN", "")
    MONGO_URI: str = os.getenv("WO31_MONGO_URI", "")
    MONGO_DB: str = os.getenv("WO31_MONGO_DB", "wo031_knowledge")
    REDIS_URL: str = os.getenv("WO31_REDIS_URL", "")
    CACHE_TTL_S: int = int(os.getenv("WO31_CACHE_TTL", "3600"))

    # ---------------- 检索评测 ----------------
    GOLDEN_SET: Path = BASE_DIR / "测试" / "data" / "eval" / "golden_qa_v1.jsonl"
    TOP_K: int = 3

    @classmethod
    def config_version(cls) -> str:
        """实验版本号：切块或向量化参数变化必须递增，保证结果可追溯。"""
        return f"{cls.PIPELINE_VERSION}-{cls.CHUNK_VERSION}-e{cls.EMBED_DIM}"

    @classmethod
    def ensure_dirs(cls) -> None:
        for d in (
            cls.DATA_DIR, cls.KNOWLEDGE_DIR, cls.RAW_DIR, cls.EVAL_DIR,
            cls.PARSED_DIR, cls.IMAGE_DIR, cls.INDEX_DIR, cls.STORE_DIR,
            cls.GRAPH_DIR, cls.SNAPSHOT_DIR, cls.LOG_DIR, cls.DOC_DIR,
        ):
            d.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
CONFIG.ensure_dirs()
