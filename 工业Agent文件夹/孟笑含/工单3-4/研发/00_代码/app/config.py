# -*- coding: utf-8 -*-
"""工单02 全局配置：路径、基线技术栈参数、LLM 接入模式。

所有脚本（ingest / rag / app / eval）统一从此处取配置，保证"一套参数、一次复现"。
"""
import io
import os

# ----------------------------------------------------------------------------
# 1. 目录约定
# ----------------------------------------------------------------------------
PKG_DIR = os.path.dirname(os.path.abspath(__file__))            # .../deliverables/00_代码/app
DELIV_DIR = os.path.dirname(os.path.dirname(PKG_DIR))            # .../deliverables
BASE = os.path.dirname(DELIV_DIR)                                # 工单1 根目录（含 deliverables/）

# 知识库源资产（工单01 盘点的 8 目录 17 篇 Markdown 仓库）
DEFAULT_KB_ROOT = os.path.join(
    BASE, "_tmp_kb", "Electrical-Equipment-Maintenance-System-main")
KB_ROOT = os.environ.get("KB_ROOT", DEFAULT_KB_ROOT)

ARTIFACTS = os.path.join(PKG_DIR, "artifacts")                   # 切块 / 向量 / 索引 / 日志落盘
ARTIFACTS_CHUNKS = os.path.join(ARTIFACTS, "chunks.jsonl")
ARTIFACTS_EMB = os.path.join(ARTIFACTS, "embeddings.npz")
ARTIFACTS_INDEX = os.path.join(ARTIFACTS, "milvus_lite_mock.db")
INGEST_MANIFEST = os.path.join(ARTIFACTS, "source_manifest.json")
CHUNK_LOG = os.path.join(ARTIFACTS, "chunking_log.jsonl")
RETRIEVAL_LOG = os.path.join(ARTIFACTS, "retrieval_trace.jsonl")
QA_LOG = os.path.join(ARTIFACTS, "qa_trace.jsonl")

# 业务交付物
BUSINESS_DIR = os.path.join(DELIV_DIR, "05_MVP最小闭环")
DOCS_DIR = os.path.join(DELIV_DIR, "docs")
BADCASES_POOL = os.path.join(BUSINESS_DIR, "badcases_pool.jsonl")
SCRIPTS_DIR = os.path.join(DELIV_DIR, "00_数据与脚本")

# 兜底：若上面的仓库目录不存在，则使用本工单随附的知识库副本（同为 8 目录结构）
KB_MD_FALLBACK = os.path.join(BUSINESS_DIR, "知识库_md")

# ----------------------------------------------------------------------------
# 2. MVP 基线技术栈（严格复现业内通用 RAG Baseline，禁止任何增强）
# ----------------------------------------------------------------------------
CHUNK_SIZE = 500                 # RecursiveCharacterTextSplitter(chunk_size=500, ...)
CHUNK_OVERLAP = 50
SEPARATORS = ["\n\n", "\n", " ", ""]   # 无语义感知：不按标题/表格切

EMBEDDING_MODEL = "BAAI/bge-large-zh-v1.5"
EMBEDDING_DIM = 1024
EMBEDDING_BATCH = 16

VECTORDB = "Milvus-Lite(mock)"   # 单节点标量集合
INDEX_TYPE = "HNSW"
METRIC_TYPE = "COSINE"
HNSW_M = 16
HNSW_EF_CONSTRUCTION = 200
HNSW_EF_SEARCH = 64

TOP_K = 3                        # Dense-only，直接截取 Top-3

LLM_MODEL = os.environ.get("LLM_MODEL", "qwen-72b-chat")
TEMPERATURE = 0.2
MAX_TOKENS = 800

# 基线 Prompt（工单原文，故意不含任何安全红线拦截）
BASELINE_PROMPT = (
    "你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。\n"
    "背景知识：{context}\n"
    "用户问题：{query}\n"
    "请给出清晰的排查与维修步骤："
)

# ----------------------------------------------------------------------------
# 3. LLM / Embedding 接入模式
#    auto：有 OPENAI_API_KEY 走真实模型，否则自动降级为确定性 Mock（离线可复现）
#    api ：强制真实模型（缺失 Key 直接报错）
#    mock：强制 Mock（评测/CI 使用，结果 100% 可复现）
# ----------------------------------------------------------------------------
LLM_MODE = os.environ.get("LLM_MODE", "auto").lower()
EMB_MODE = os.environ.get("EMB_MODE", "auto").lower()

OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com/v1")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
EMB_API_BASE_URL = os.environ.get("EMB_API_BASE_URL", "https://api.siliconflow.cn/v1")
EMB_API_KEY = os.environ.get("EMB_API_KEY", OPENAI_API_KEY)

# 工单中使用的 OpenAI 兼容 Key 环境变量兼容名（DEEPSEEK_API_KEY 亦可）
if not OPENAI_API_KEY:
    OPENAI_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
if not EMB_API_KEY:
    EMB_API_KEY = OPENAI_API_KEY

GOLDEN_SET = os.path.join(BUSINESS_DIR, "golden_test_set.jsonl")


def ensure_dirs():
    for p in (ARTIFACTS, BUSINESS_DIR, DOCS_DIR):
        if not os.path.isdir(p):
            os.makedirs(p)


def rel(path):
    """输出报告中使用的相对路径（统一正斜杠，跨平台可读）。"""
    try:
        return os.path.relpath(path, BASE).replace("\\", "/")
    except ValueError:
        return path


def read_jsonl(path):
    import json
    rows = []
    if not os.path.exists(path):
        return rows
    with io.open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def append_jsonl(path, obj):
    import json
    ensure_dirs()
    with io.open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
