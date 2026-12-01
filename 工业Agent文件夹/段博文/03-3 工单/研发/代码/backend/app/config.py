"""
工单03-3 工业设备故障智能诊断Agent —— 全局配置模块。

本文件集中管理路径、运行模式、阈值等配置项，避免硬编码散落在业务代码中。
所有配置均支持通过环境变量覆盖，便于在开发机、Docker、生产环境之间切换。
"""
import os
from pathlib import Path


# ============ 1. 路径配置 ============
BASE_DIR = Path(__file__).resolve().parent.parent  # backend 根目录（app 的上一级）
DATA_DIR = BASE_DIR / "data"                        # 数据目录（知识库、SCADA 快照、图谱）
KB_DIR = DATA_DIR / "kb"                            # 工业知识库目录（Markdown 文档）
SCADA_FILE = DATA_DIR / "scada" / "points.json"     # SCADA 测点与告警的本地快照（MOCK 数据）
GRAPH_FILE = DATA_DIR / "graph" / "industrial_graph.json"  # 工业知识图谱（Neo4j 的离线镜像）
GOLDEN_FILE = DATA_DIR / "golden" / "golden_test_set.jsonl"  # 黄金测试集
TRACE_DIR = DATA_DIR / "traces"                     # 链路追踪日志目录
MEMORY_DIR = DATA_DIR / "memory"                    # 情景记忆 / 长期记忆的本地持久化目录
CONFIG_DIR = BASE_DIR / "configs" / "agent"         # Prompt 与多 Agent 的版本化配置
PROMPT_DIR = BASE_DIR / "prompts"                   # 系统提示词与 Few-shot 样例

# 启动时确保运行期目录存在，避免首次写入报错
for _d in (TRACE_DIR, MEMORY_DIR, MEMORY_DIR / "episodic", MEMORY_DIR / "long_term"):
    _d.mkdir(parents=True, exist_ok=True)


# ============ 2. 服务配置 ============
HOST = os.getenv("APP_HOST", "127.0.0.1")           # 监听地址
PORT = int(os.getenv("APP_PORT", "8023"))            # 监听端口（03-3 使用 8023，与 03-4 的 8024 区分）
APP_NAME = "工业设备故障智能诊断Agent"
APP_VERSION = "1.0.0"

# 大模型模式：offline=离线确定性推理器（无 API Key 也能完整跑通）；online=调用 OpenAI 兼容接口
LLM_MODE = os.getenv("LLM_MODE", "offline").lower()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")  # OpenAI 兼容地址
LLM_API_KEY = os.getenv("LLM_API_KEY", "")            # 密钥；为空则自动降级为离线模式
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")   # 模型名称
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))  # 低温度让诊断结论更稳定

# SCADA 模式：mock=读取本地快照并明确标记 MOCK；live=调用真实 Scada-LTS REST API
SCADA_MODE = os.getenv("SCADA_MODE", "mock").lower()
SCADA_BASE_URL = os.getenv("SCADA_BASE_URL", "http://127.0.0.1:8080/Scada-LTS")  # Scada-LTS 根地址
SCADA_USERNAME = os.getenv("SCADA_USERNAME", "admin")
SCADA_PASSWORD = os.getenv("SCADA_PASSWORD", "admin")
SCADA_TIMEOUT = float(os.getenv("SCADA_TIMEOUT", "5"))       # 单次调用超时（秒），对应工单“超时 5s”
SCADA_RETRY = int(os.getenv("SCADA_RETRY", "2"))             # 失败重试次数上限（不超过 2 次）
SCADA_CONCURRENCY = int(os.getenv("SCADA_CONCURRENCY", "6"))  # 并发查询测点的并发度上限

# 外部业务系统（03-4）工具地址；不可达时自动使用内置 Mock，返回结果标记 MOCK
ENTERPRISE_BASE_URL = os.getenv("ENTERPRISE_BASE_URL", "http://127.0.0.1:8024")
ENTERPRISE_TIMEOUT = float(os.getenv("ENTERPRISE_TIMEOUT", "3"))

# Redis / MongoDB / MySQL 连接串（缺省回落为本地实现，保证离线可运行）
REDIS_URL = os.getenv("REDIS_URL", "")
MONGO_URL = os.getenv("MONGO_URL", "")
MYSQL_URL = os.getenv("MYSQL_URL", "")


# ============ 3. Agent 运行约束 ============
MAX_STEPS = int(os.getenv("MAX_STEPS", "20"))        # 最大执行步数（工单要求 ≤20）
MAX_TOOL_CALLS = int(os.getenv("MAX_TOOL_CALLS", "15"))  # 最大工具调用次数（工单要求 ≤15）
MAX_HANDOFFS = int(os.getenv("MAX_HANDOFFS", "8"))   # 多 Agent 最大交接次数（工单要求 ≤8）
CONFIDENCE_REVIEW_THRESHOLD = float(os.getenv("CONFIDENCE_REVIEW_THRESHOLD", "0.75"))  # 低于该值转人工
CONFIDENCE_HIGH_THRESHOLD = float(os.getenv("CONFIDENCE_HIGH_THRESHOLD", "0.90"))      # 高置信度阈值
SESSION_TTL_SECONDS = int(os.getenv("SESSION_TTL_SECONDS", "3600"))  # 短期记忆过期时间（1 小时）
SEMANTIC_CACHE_THRESHOLD = float(os.getenv("SEMANTIC_CACHE_THRESHOLD", "0.92"))  # 语义缓存相似度阈值
SEMANTIC_CACHE_TTL = int(os.getenv("SEMANTIC_CACHE_TTL", "1800"))               # 语义缓存有效期（30 分钟）

# 成本口径（用于生成 Token 成本报表；元 / 千 Token）
PRICE_INPUT_PER_1K = float(os.getenv("PRICE_INPUT_PER_1K", "0.001"))
PRICE_OUTPUT_PER_1K = float(os.getenv("PRICE_OUTPUT_PER_1K", "0.002"))


# ============ 4. 安全与数据可信度 ============
# 安全红线库文件；诊断输出前必须逐条校验维修步骤
SAFETY_RULE_FILE = KB_DIR / "电气安全红线十条.md"

# 证据等级：真实采集 > 模拟采集 > 历史知识 > 模型推理（用于前端展示与置信度惩罚）
EVIDENCE_LEVEL = {
    "SCADA_LIVE": 1.0,     # 真实 SCADA 采集
    "SCADA_MOCK": 0.7,     # 明确标记 MOCK 的模拟采样
    "KNOWLEDGE": 0.8,      # 知识库检索证据
    "GRAPH": 0.75,         # 知识图谱关系证据
    "MEMORY": 0.5,         # 历史记忆（不得当作当前证据）
    "INFERENCE": 0.4,      # 模型推理
}
