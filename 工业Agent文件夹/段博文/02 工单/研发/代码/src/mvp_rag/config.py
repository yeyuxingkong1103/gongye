# -*- coding: utf-8 -*-
"""
MVP 通用 RAG 全局配置
=====================
本文件集中管理"工单02 MVP 基线"的全部可调参数，保证：
1. 参数与工单要求逐项对应（chunk_size=500 / overlap=50 / Top-3 / 1024 维 / HNSW 余弦）；
2. 其它模块只读配置，不散落魔法数字；
3. 支持通过环境变量切换嵌入后端与生成后端，便于在离线环境与生产环境之间平移。
"""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_flag(name: str, default: str = "0") -> bool:
    """把环境变量解析为布尔值，1/true/yes 都视为真。"""
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    """MVP 运行期配置（不可变，避免运行中被意外改写）。"""

    # ---- 路径：代码根目录为 src 的上一级（即 研发/代码） ----
    code_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent)
    # 知识库：工单01 确立的 8 大目录 17 份 Markdown，整体挂载
    kb_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / "data" / "knowledge_base")
    data_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / "data")
    index_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / "data" / "index")

    # ---- 基线技术栈参数（工单02 第二章 3 节，禁止随意调整） ----
    chunk_size: int = 500          # 固定字符切块长度
    chunk_overlap: int = 50        # 相邻块重叠字符数
    top_k: int = 3                 # 单路稠密检索深度 K=3
    embedding_dim: int = 1024      # 向量维度（bge-large-zh-v1.5 原生 1024）
    embedding_model: str = "BAAI/bge-large-zh-v1.5"
    hnsw_m: int = 32               # HNSW 每个节点的邻居数
    hnsw_ef_search: int = 64       # HNSW 查询时的候选队列长度
    metric: str = "cosine"         # 距离度量：余弦相似度

    # ---- 分隔符：与 RecursiveCharacterTextSplitter 默认一致 ----
    separators: tuple = ("\n\n", "\n", " ", "")

    # ---- 生成模型 ----
    llm_mode: str = field(default_factory=lambda: os.environ.get("MVP_LLM_MODE", "offline"))
    llm_base_url: str = field(default_factory=lambda: os.environ.get("MVP_LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("MVP_LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.environ.get("MVP_LLM_MODEL", "qwen-72b-chat"))
    max_answer_tokens: int = 512

    # ---- 嵌入后端：lsa（离线语义，本仓库默认）/ hashing（离线哈希）/ bge（生产） ----
    embed_backend: str = field(default_factory=lambda: os.environ.get("MVP_EMBED_BACKEND", "lsa"))

    # ---- 评测与留痕 ----
    golden_path: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / "data" / "golden_qa_v1.jsonl")
    badcase_path: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / "data" / "badcases_pool.jsonl")
    eval_out_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / "data" / "eval_results")

    # ---- 白盒工作台 ----
    preset_badcases: tuple = (
        ("ERR04", "主起升汇川变频器跳红灯报 ERR04，启动不了怎么修？"),
        ("ERR02", "变频器报 ERR02 欠压，是不是进线电压低了？"),
        ("KM1", "KM1 接触器打火吸不上，电机哼哼不转怎么办？"),
        ("QF2", "QF2 断路器一合就跳，怎么排查？"),
        ("BF红灯", "PLC 从站 BF 红灯闪烁掉线，怎么处理？"),
    )


SETTINGS = Settings()

# 目录兜底创建：首次运行即保证索引/结果目录存在
for _p in (SETTINGS.index_dir, SETTINGS.eval_out_dir):
    _p.mkdir(parents=True, exist_ok=True)
