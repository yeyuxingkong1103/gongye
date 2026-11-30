# -*- coding: utf-8 -*-
"""MVP 全局配置（一个项目内与交付物共用口径）

所有路径/参数集中在此，管线各模块（mvp_ingest / mvp_retriever / mvp_qa /
eval_mvp_pipeline / app_mvp_debugger）统一 import，避免口径漂移。
"""
import os

# ---------------- 运行环境预置（必须在任何模型加载之前生效） ----------------
# 1) 摘掉沙箱注入的 *_proxy 变量，避免对 huggingface 校验请求被本地代理劫持拖死；
# 2) 离线优先：默认只加载本机 HF 缓存；要下载 bge-large 时设 MVP_ALLOW_DOWNLOAD=1
for _k in [k for k in os.environ if k.lower().endswith("_proxy")]:
    os.environ.pop(_k, None)
if os.environ.get("MVP_ALLOW_DOWNLOAD", "") != "1":
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# ---------------- 项目路径 ----------------
# 项目根目录（部署/测试/设计/研发/优化 五个文件夹所在位置）
PROJECT_ROOT = r"C:/Users/92842/Desktop/人工智能NLP-工业设备故障智能诊断与工单管理Agent"
# 解压后的知识库仓库（8 大目录 17+ 文档，= "数据挂载"对象）
KB_ROOT = os.path.join(PROJECT_ROOT, "_kb", "Electrical-Equipment-Maintenance-System-main")
# 向量索引与元数据落盘目录（离线建库产物）
INDEX_DIR = os.path.join(PROJECT_ROOT, "研发", "mvp_index")
# 黄金测试集 / Badcase 池 / 评测报告落盘位置（对齐"测试"文件夹）
TEST_DIR = os.path.join(PROJECT_ROOT, "测试")

# ---------------- 分块策略（方案指定，故意保留通用方案缺陷） ----------------
CHUNK_SIZE = 500 # 固定字符切块大小（不做版面分析/语义感知）
CHUNK_OVERLAP = 50 # 重叠字符数
SEPARATORS = ["\n\n", "\n", " ", ""] # 与 RecursiveCharacterTextSplitter 默认一致

# ---------------- 向量化模型（三级降级策略，保证离线可跑通） ----------------
# 首选：方案指定的通用开源中文嵌入模型（1024 维）
EMBED_PRIMARY = "BAAI/bge-large-zh-v1.5"
# 次选：本机 HF 缓存中已有的小模型（512 维，仅降级运行时使用）
EMBED_FALLBACK = "BAAI/bge-small-zh-v1.5"
# 兜底：两者都不可用时使用字符 n-gram 哈希嵌入（可复现，仅供链路演示）

# ---------------- 检索参数（纯向量 Dense-only 基线） ----------------
TOP_K = 3 # 检索深度 K=3（方案指定）
HIT_K = 3 # Hit@K 统计口径与 TOP_K 一致

# ---------------- 生成模型（OpenAI 兼容接口，未配置则走抽取式兜底） ----------------
# 兼容 Ollama / vLLM / DeepSeek 等本地或远端服务；通过环境变量注入
LLM_BASE_URL = os.environ.get("MVP_LLM_BASE_URL", "") # 如 http://localhost:11434/v1
LLM_API_KEY = os.environ.get("MVP_LLM_API_KEY", "EMPTY")
LLM_MODEL = os.environ.get("MVP_LLM_MODEL", "qwen2.5:14b")

# ---------------- 简单 Prompt 模板（方案指定原文：无安全红线拦截） ----------------
PROMPT_TEMPLATE = (
    "你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。\n"
    "背景知识：{context}\n"
    "用户问题：{query}\n"
    "请给出清晰的排查与维修步骤：\n"
)

# ---------------- Badcase 三大缺陷类型（与分类口径一致） ----------------
DEFECT_TYPES = ["故障码语义漂移", "表格/安全框被切碎", "缺乏动态动作"]
DEFECT_CODES = ["CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"]


def ensure_dirs():
    """初始化索引/测试目录，目录不存在则创建"""
    os.makedirs(INDEX_DIR, exist_ok=True)
    os.makedirs(TEST_DIR, exist_ok=True)
    return INDEX_DIR, TEST_DIR
