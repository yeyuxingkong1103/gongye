"""
工单04 工业设备故障智能诊断Agent —— 全局配置。

集中管理路径、模型服务、部署形态、检索策略、外部系统超时/重试/熔断、
安全阈值与成本口径。所有配置均可用环境变量覆盖，便于开发机、Docker 与
工厂内网生产环境之间切换。
"""
import os
from pathlib import Path

# ============ 1. 路径 ============
BASE_DIR = Path(__file__).resolve().parent.parent   # backend 根目录
DATA_DIR = BASE_DIR / "data"                         # 数据目录
KB_DIR = DATA_DIR / "kb"                             # 工业知识库（Markdown）
GRAPH_FILE = DATA_DIR / "graph" / "industrial_graph.json"   # 知识图谱离线镜像
SCADA_FILE = DATA_DIR / "scada" / "points.json"      # Scada-LTS 测点快照（MOCK）
DB_PATH = Path(os.getenv("AGENT_DB_PATH", str(DATA_DIR / "agent.db")))  # 业务库
TRACE_DIR = Path(os.getenv("AGENT_TRACE_DIR", str(DATA_DIR / "traces")))  # Trace JSONL
UPLOAD_DIR = Path(os.getenv("AGENT_UPLOAD_DIR", str(DATA_DIR / "uploads")))  # 拍照上传
BACKUP_DIR = Path(os.getenv("AGENT_BACKUP_DIR", str(DATA_DIR / "backups")))  # 备份目录
FRONTEND_DIR = BASE_DIR.parent / "frontend"          # 前端静态资源

for _d in (DATA_DIR, TRACE_DIR, UPLOAD_DIR, BACKUP_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ============ 2. 服务 ============
APP_NAME = "工业设备故障智能诊断与工单管理Agent"
APP_VERSION = os.getenv("AGENT_VERSION", "1.0.0")
HOST = os.getenv("AGENT_HOST", "127.0.0.1")
PORT = int(os.getenv("AGENT_PORT", "8034"))
DEPLOY_MODE = os.getenv("AGENT_DEPLOY_MODE", "native").lower()   # native | docker | offline
BASES = ["华东基地", "华南基地", "西南基地"]                       # 三大生产基地

# ============ 3. 模型服务（中心-边缘） ============
# offline=确定性离线推理器（无 GPU/API 亦可完整跑通，明确标记 OFFLINE）；
# remote = 调用本地 vLLM 的 OpenAI 兼容接口。
LLM_MODE = os.getenv("LLM_MODE", "offline").lower()
VLLM_BASE_URL = os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8001/v1")
VLLM_API_KEY = os.getenv("VLLM_API_KEY", "inner-net-token")
CENTER_MODEL = os.getenv("CENTER_MODEL", "Qwen2.5-72B-Instruct")
EDGE_MODEL = os.getenv("EDGE_MODEL", "Qwen2.5-7B-Instruct")
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "30"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "1024"))
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))
LLM_CONTEXT_WINDOW = int(os.getenv("LLM_CONTEXT_WINDOW", "32768"))
# 量化方案与部署形态（仅用于报告与成本口径标注）
CENTER_QUANT = os.getenv("CENTER_QUANT", "FP8")
EDGE_QUANT = os.getenv("EDGE_QUANT", "INT4")
# 价格（元 / 千 Token），按中心/边缘分别计量
PRICE = {
    "center_input": float(os.getenv("PRICE_CENTER_INPUT", "0.004")),
    "center_output": float(os.getenv("PRICE_CENTER_OUTPUT", "0.012")),
    "edge_input": float(os.getenv("PRICE_EDGE_INPUT", "0.0008")),
    "edge_output": float(os.getenv("PRICE_EDGE_OUTPUT", "0.0024")),
}
# 任务路由阈值：复杂故障（短代码/多证据/长描述）走中心 72B，简单问答走边缘 7B
EDGE_MAX_CHARS = int(os.getenv("EDGE_MAX_CHARS", "40"))
EDGE_MAX_EVIDENCE = int(os.getenv("EDGE_MAX_EVIDENCE", "1"))

# ============ 4. 检索 ============
# optimized=黑话归一化 + 混合检索 + 重排（04 生产版本）；baseline=03 基线（用于优化对比）
RETRIEVAL_PROFILE = os.getenv("RETRIEVAL_PROFILE", "optimized").lower()
TOP_K = int(os.getenv("RETRIEVAL_TOP_K", "6"))
CANDIDATE_K = int(os.getenv("RETRIEVAL_CANDIDATE_K", "12"))
RRF_K = int(os.getenv("RETRIEVAL_RRF_K", "60"))
# 向量库：auto=优先 Milvus，不可用时降级本地 TF-IDF 索引（保证工厂断网可运行）
VECTOR_BACKEND = os.getenv("VECTOR_BACKEND", "auto").lower()
MILVUS_URI = os.getenv("MILVUS_URI", "http://127.0.0.1:19530")
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://127.0.0.1:7687")

# ============ 5. 外部系统 ============
SCADA_MODE = os.getenv("SCADA_MODE", "mock").lower()          # mock | live | fault
SCADA_BASE_URL = os.getenv("SCADA_BASE_URL", "http://127.0.0.1:8080/Scada-LTS")
SCADA_TIMEOUT = float(os.getenv("SCADA_TIMEOUT", "5"))
SCADA_RETRY = int(os.getenv("SCADA_RETRY", "2"))
ERP_MODE = os.getenv("ERP_MODE", "mock").lower()
EAM_MODE = os.getenv("EAM_MODE", "mock").lower()
ERP_TIMEOUT = float(os.getenv("ERP_TIMEOUT", "3"))
EAM_TIMEOUT = float(os.getenv("EAM_TIMEOUT", "3"))
RETRY_BACKOFF = float(os.getenv("RETRY_BACKOFF", "0.2"))
# 熔断：连续失败 N 次后 OPEN，OPEN 持续 T 秒后进入 HALF_OPEN 探测
BREAKER_FAIL_THRESHOLD = int(os.getenv("BREAKER_FAIL_THRESHOLD", "3"))
BREAKER_RESET_SECONDS = float(os.getenv("BREAKER_RESET_SECONDS", "30"))

# ============ 6. 缓存与成本 ============
CACHE_TTL = int(os.getenv("CACHE_TTL", "1800"))                # 结果缓存 30 分钟
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "1") == "1"          # 压测基线可关闭以测量真实推理链路
CACHE_MAX_ITEMS = int(os.getenv("CACHE_MAX_ITEMS", "2000"))
PERSIST_DIAGNOSES = os.getenv("PERSIST_DIAGNOSES", "1") == "1"  # 压测隔离写库影响时可关闭
PERSIST_COST = os.getenv("PERSIST_COST", "1") == "1"            # 成本明细落库开关
REDIS_URL = os.getenv("REDIS_URL", "")                          # 为空则用本地 SQLite 缓存
CACHE_PRICE_SAVING = float(os.getenv("CACHE_PRICE_SAVING", "1.0"))  # 命中即视为省下同额成本

# ============ 7. 安全与审计 ============
JWT_SECRET = os.getenv("JWT_SECRET", "industrial-agent-inner-net-secret-2026")
JWT_ALG = "HS256"
ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "120"))
REFRESH_TOKEN_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
CONFIDENCE_REVIEW_THRESHOLD = float(os.getenv("CONFIDENCE_REVIEW_THRESHOLD", "0.60"))
CONFIDENCE_AUTO_WORKORDER = float(os.getenv("CONFIDENCE_AUTO_WORKORDER", "0.75"))
LOG_MASK_ENABLED = os.getenv("LOG_MASK_ENABLED", "1") == "1"

# 证据可信度：真实采集 > 模拟采集 > 知识库 > 图谱 > 模型推理
EVIDENCE_LEVEL = {
    "SCADA_LIVE": 1.0, "SCADA_MOCK": 0.7, "KNOWLEDGE": 0.85,
    "GRAPH": 0.8, "MEMORY": 0.5, "INFERENCE": 0.4,
}
