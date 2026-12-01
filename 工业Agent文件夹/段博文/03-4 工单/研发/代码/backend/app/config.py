"""
工单03-4 智能工单管理 Agent —— 全局配置。
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DOC_DIR = DATA_DIR / "documents" / "workorders"
SNAPSHOT_DIR = DATA_DIR / "knowledge" / "snapshots"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
LOG_DIR = DATA_DIR / "logs"
for _d in (DOC_DIR, SNAPSHOT_DIR, LOG_DIR, DATA_DIR / "knowledge" / "vectors", DATA_DIR / "knowledge" / "graph"):
    _d.mkdir(parents=True, exist_ok=True)

HOST = os.getenv("APP_HOST", "127.0.0.1")
PORT = int(os.getenv("APP_PORT", "8024"))
APP_NAME = "工业智能工单管理Agent"
APP_VERSION = "1.0.0"

# 存储：开发态 SQLite / 本地 JSON；生产替换 MySQL / MongoDB / Redis（连接串存在时自动启用）
MYSQL_URL = os.getenv("MYSQL_URL", "")
MONGO_URL = os.getenv("MONGO_URL", "")
REDIS_URL = os.getenv("REDIS_URL", "")
SQLITE_FILE = DATA_DIR / "workorders.db"

# ERP / EAM 契约
ERP_TIMEOUT = float(os.getenv("ERP_TIMEOUT", "1.0"))
ERP_RETRY = int(os.getenv("ERP_RETRY", "2"))
ERP_CONCURRENCY = int(os.getenv("ERP_CONCURRENCY", "6"))
EAM_BASE_URL = os.getenv("EAM_BASE_URL", "http://127.0.0.1:8024")
EAM_TIMEOUT = float(os.getenv("EAM_TIMEOUT", "3"))
EAM_SCENARIO = os.getenv("EAM_SCENARIO", "normal")  # normal/fail，用于演示接口异常

# 派工评分权重：Score = 0.35S + 0.25E + 0.20W + 0.20L
DISPATCH_WEIGHTS = {"skill": 0.35, "experience": 0.25, "workload": 0.20, "location": 0.20}
MIN_DISPATCH_SCORE = float(os.getenv("MIN_DISPATCH_SCORE", "0.55"))
MAX_RECOMMEND = 3

# 知识飞轮
KNOWLEDGE_COMMIT_SHA = os.getenv("KNOWLEDGE_COMMIT_SHA", "local-dev-0001")
REGRESSION_MIN_PASS_RATE = float(os.getenv("REGRESSION_MIN_PASS_RATE", "0.9"))

# MCP
MCP_SERVER_NAME = "industrial-tool-server"
MCP_SERVER_VERSION = "1.0.0"
MCP_PROTOCOL_VERSION = "2024-11-05"

# 权限矩阵：角色 → 允许动作
ROLE_PERMISSIONS = {
    "technician": {"workorder:read", "feedback:submit", "workorder:create"},
    "supervisor": {"workorder:read", "workorder:create", "dispatch:approve", "erp:transfer:approve", "eam:create"},
    "expert": {"workorder:read", "review:approve", "knowledge:publish"},
    "admin": {"*"},
}
