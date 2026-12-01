# -*- coding: utf-8 -*-
"""MVP 通用 RAG 全局配置。

设计原则：本阶段严格复现业内通用 Baseline（纯向量检索 + 固定切块），
不引入语义分块、重排、知识图谱或结构化 Agent —— 那些属于工单03。
所有可调参数集中在此，便于复现与对照实验。
"""
import os
from pathlib import Path


class Config:
    """集中式配置对象（只读约定：实例属性在进程启动时确定）。"""

    # ---------- 目录 ----------
    BASE_DIR: Path = Path(__file__).resolve().parents[3]
    DATA_DIR: Path = BASE_DIR / "data"
    KB_DIR: Path = BASE_DIR / "研发" / "data" / "knowledge_base"
    INDEX_NPZ: Path = DATA_DIR / "vectors.npz"
    INDEX_META: Path = DATA_DIR / "index_meta.json"
    GOLDEN_SET: Path = BASE_DIR / "测试" / "data" / "golden_qa_v1.jsonl"
    BADCASE_POOL: Path = BASE_DIR / "优化" / "badcases_pool.jsonl"
    EVAL_RESULT: Path = BASE_DIR / "优化" / "eval_results_raw.json"

    # ---------- 分块（通用固定字符切块，无语义感知） ----------
    CHUNK_SIZE: int = 500
    CHUNK_OVERLAP: int = 50
    SEPARATORS: tuple = ("\n\n", "\n", " ", "")

    # ---------- 向量化 ----------
    # 默认使用 BAAI/bge-large-zh-v1.5（1024 维）；可用环境变量覆盖为本地路径
    EMBED_MODEL: str = os.getenv("MVP_EMBED_MODEL", "BAAI/bge-large-zh-v1.5")
    EMBED_DIM: int = 1024
    EMBED_BATCH: int = 32
    # bge 官方建议：检索任务给 query 加指令前缀以提升效果；设为 0 可关闭对照
    BGE_QUERY_INSTRUCTION: str = "为这个句子生成表示以用于检索相关文章："
    USE_QUERY_INSTRUCTION: bool = os.getenv("MVP_QUERY_INSTRUCTION", "1") == "1"
    # 后端：bge（默认，符合基线要求）；hash（仅离线兜底，不用于验收）
    EMBED_BACKEND: str = os.getenv("MVP_EMBED_BACKEND", "bge")

    # ---------- 向量库（Qdrant 单节点，HNSW + 余弦） ----------
    COLLECTION: str = "eems_mvp"
    DISTANCE: str = "cosine"
    HNSW_M: int = 16
    HNSW_EF_CONSTRUCT: int = 100

    # ---------- 检索 ----------
    TOP_K: int = 3  # 基线固定 Top-3

    # ---------- 生成（基座模型，OpenAI 兼容协议） ----------
    LLM_BASE_URL: str = os.getenv("MVP_LLM_BASE_URL", "")
    LLM_API_KEY: str = os.getenv("MVP_LLM_API_KEY", "")
    LLM_MODEL: str = os.getenv("MVP_LLM_MODEL", "deepseek-chat")
    LLM_TIMEOUT: int = int(os.getenv("MVP_LLM_TIMEOUT", "60"))
    LLM_MAX_TOKENS: int = int(os.getenv("MVP_LLM_MAX_TOKENS", "800"))
    LLM_TEMPERATURE: float = float(os.getenv("MVP_LLM_TEMPERATURE", "0.2"))

    # 简单 Prompt 模板（无安全红线拦截 —— 正是要暴露的缺陷）
    PROMPT_TEMPLATE: str = (
        "你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。\n"
        "背景知识：{context}\n"
        "用户问题：{query}\n"
        "请给出清晰的排查与维修步骤："
    )

    @classmethod
    def ensure_dirs(cls) -> None:
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls.KB_DIR.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
