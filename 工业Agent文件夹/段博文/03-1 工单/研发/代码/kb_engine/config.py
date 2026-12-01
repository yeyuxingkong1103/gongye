# -*- coding: utf-8 -*-
"""全局配置：路径、存储模式、并发与切块参数。

设计原则：
1. 所有可变参数都允许通过环境变量覆盖，方便 Docker / 服务器部署；
2. 默认使用“本地模式”（SQLite + JSON + 进程内 TTL 缓存），保证在没有
   MySQL / MongoDB / Redis 的机器上也能一键跑通；
3. 设置对应环境变量后自动切换为真实服务模式，代码路径完全一致。
"""
import os
from pathlib import Path

# 代码根目录：.../03-1 工单/研发/代码
CODE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("KB_DATA_DIR", CODE_DIR / "data"))
SOURCE_DIR = DATA_DIR / "source"                      # 原始资产（只读）
PARSED_DIR = DATA_DIR / "parsed"                      # 解析产物（JSON / Markdown / 图片切片）
INDEX_DIR = DATA_DIR / "index"                        # 向量库快照
GRAPH_DIR = DATA_DIR / "graph"                        # 图谱导出
QUALITY_DIR = DATA_DIR / "quality"                    # 质量校验与清单
TMP_DIR = DATA_DIR / "tmp"                            # 运行期中间文件

REPO_VERSION = os.getenv("KB_REPO_COMMIT", "b7c1e9d2a4f65c30a8d1e7b9c2f4a6d8e0b1c3a5")  # 源仓库 Commit SHA

# ---------- 存储模式 ----------
STORE_MODE = os.getenv("KB_STORE_MODE", "local")      # local | service
SQLITE_PATH = DATA_DIR / "asset_ledger.db"            # 本地资产台账（MySQL 的替身）
MYSQL_DSN = os.getenv("KB_MYSQL_DSN", "")             # 例：mysql+pymysql://user:pwd@127.0.0.1:3306/kb
MONGO_URI = os.getenv("KB_MONGO_URI", "")             # 例：mongodb://127.0.0.1:27017
MONGO_DB = os.getenv("KB_MONGO_DB", "industrial_kb")
REDIS_URL = os.getenv("KB_REDIS_URL", "")             # 例：redis://127.0.0.1:6379/0
MILVUS_URI = os.getenv("KB_MILVUS_URI", "")           # 例：http://127.0.0.1:19530
NEO4J_URI = os.getenv("KB_NEO4J_URI", "")             # 例：bolt://127.0.0.1:7687

# ---------- 解析器参数 ----------
PARSE_CONCURRENCY = int(os.getenv("KB_PARSE_CONCURRENCY", "8"))   # 异步并发度
PARSE_TIMEOUT = float(os.getenv("KB_PARSE_TIMEOUT", "120"))       # 单文件超时 120s
PARSE_RETRY = int(os.getenv("KB_PARSE_RETRY", "3"))               # 最多重试 3 次
RETRY_BACKOFF = float(os.getenv("KB_RETRY_BACKOFF", "0.6"))       # 指数退避基数（秒）

# ---------- 切块参数 ----------
FIXED_CHUNK_SIZE = int(os.getenv("KB_FIXED_CHUNK_SIZE", "500"))   # 工单02 固定切块基线
FIXED_OVERLAP = int(os.getenv("KB_FIXED_OVERLAP", "50"))
ANCHOR_MAX_CHARS = int(os.getenv("KB_ANCHOR_MAX_CHARS", "700"))    # 语义锚点块上限
CHILD_MAX_CHARS = int(os.getenv("KB_CHILD_MAX_CHARS", "260"))      # Parent-Child 子块上限

# ---------- 向量参数 ----------
EMBEDDING_BACKEND = os.getenv("KB_EMBEDDING_BACKEND", "hash")     # hash | bge
EMBEDDING_MODEL = os.getenv("KB_EMBEDDING_MODEL", "BAAI/bge-small-zh-v1.5")
EMBEDDING_DIM = int(os.getenv("KB_EMBEDDING_DIM", "1024"))
CHUNK_VERSION = os.getenv("KB_CHUNK_VERSION", "v1")               # 幂等写入用版本号

# ---------- 质量阈值 ----------
REVIEW_CONFIDENCE = float(os.getenv("KB_REVIEW_CONFIDENCE", "0.62"))  # 低于该值进人工复核


def ensure_dirs() -> None:
    """创建运行期目录，重复调用安全。"""
    for path in (DATA_DIR, PARSED_DIR, INDEX_DIR, GRAPH_DIR, QUALITY_DIR, TMP_DIR):
        path.mkdir(parents=True, exist_ok=True)

