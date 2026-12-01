# -*- coding: utf-8 -*-
"""
全局配置模块
------------
本模块集中管理项目路径、模型接入方式、检索/诊断阈值、外部系统连接参数。
所有配置均可通过项目根目录或 02-研发 目录下的 `.env` 文件覆盖，避免密钥写入代码。

设计要点：
1. 使用 dataclass 封装配置，提供单例访问，避免各处重复读取环境变量。
2. 默认使用离线 Mock 模式，保证在无外网、无 GPU 的机器上也能完整跑通演示链路。
3. 所有运行时产物统一落在 02-研发/data/runtime 下，便于备份、回滚与审计。
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional


# ---------------------------------------------------------------------------
# 路径常量：以本文件位置反推项目根目录，保证从任意工作目录启动都能定位资源
# ---------------------------------------------------------------------------
APP_DIR = Path(__file__).resolve().parent.parent          # 02-研发/app
PROJECT_DIR = APP_DIR.parent                              # 02-研发
WORKSPACE_DIR = PROJECT_DIR.parent                        # 项目根目录 d:\项目\工业设备

DATA_DIR = PROJECT_DIR / "data"
KB_ROOT = DATA_DIR / "knowledge_base" / "Electrical-Equipment-Maintenance-System-main"
RUNTIME_DIR = DATA_DIR / "runtime"
FRONTEND_DIR = PROJECT_DIR / "frontend"
CONFIG_DIR = PROJECT_DIR / "configs"

# 运行时子目录：分门别类落盘，便于测试报告直接引用
for _sub in ("index", "graph", "traces", "workorders", "badcases", "eval", "snapshots", "logs"):
    (RUNTIME_DIR / _sub).mkdir(parents=True, exist_ok=True)


def _load_env_file(path: Path) -> None:
    """读取简单的 KEY=VALUE 形式 .env，已存在的环境变量优先（不覆盖）。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


# 先加载根目录，再加载研发目录；后者可覆盖前者的默认值（但已写入的环境变量优先）
_load_env_file(WORKSPACE_DIR / ".env")
_load_env_file(PROJECT_DIR / ".env")


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


def _env_int(key: str, default: int) -> int:
    try:
        return int(os.environ.get(key, default))
    except (TypeError, ValueError):
        return default


def _env_float(key: str, default: float) -> float:
    try:
        return float(os.environ.get(key, default))
    except (TypeError, ValueError):
        return default


def _env_bool(key: str, default: bool) -> bool:
    return str(os.environ.get(key, str(default))).lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    """项目全局配置对象。"""

    # ---------------- 基础信息 ----------------
    app_name: str = "工业设备故障智能诊断与工单管理 Agent"
    app_version: str = _env("APP_VERSION", "v1.0.0")
    commit_sha: str = _env("COMMIT_SHA", "local-dev")
    site_default: str = _env("DEFAULT_SITE", "East_China")

    # ---------------- 路径 ----------------
    project_dir: Path = PROJECT_DIR
    data_dir: Path = DATA_DIR
    kb_root: Path = KB_ROOT
    runtime_dir: Path = RUNTIME_DIR
    frontend_dir: Path = FRONTEND_DIR
    config_dir: Path = CONFIG_DIR

    @property
    def index_dir(self) -> Path:
        return self.runtime_dir / "index"

    @property
    def graph_dir(self) -> Path:
        return self.runtime_dir / "graph"

    @property
    def trace_dir(self) -> Path:
        return self.runtime_dir / "traces"

    @property
    def workorder_dir(self) -> Path:
        return self.runtime_dir / "workorders"

    @property
    def badcase_dir(self) -> Path:
        return self.runtime_dir / "badcases"

    @property
    def eval_dir(self) -> Path:
        return self.runtime_dir / "eval"

    @property
    def snapshot_dir(self) -> Path:
        return self.runtime_dir / "snapshots"

    @property
    def golden_set_path(self) -> Path:
        return self.data_dir / "golden_test_set.jsonl"

    # ---------------- 模型接入 ----------------
    # LLM_MODE: mock（离线规则）/ openai（兼容 vLLM、DeepSeek、Qwen 的 OpenAI 协议）
    llm_mode: str = _env("LLM_MODE", "mock")
    llm_base_url: str = _env("LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    llm_api_key: str = _env("LLM_API_KEY", "")
    llm_model: str = _env("LLM_MODEL", "Qwen2.5-14B-Instruct")
    llm_timeout: int = _env_int("LLM_TIMEOUT", 60)
    llm_max_tokens: int = _env_int("LLM_MAX_TOKENS", 1024)
    llm_temperature: float = _env_float("LLM_TEMPERATURE", 0.1)
    embedding_model: str = _env("EMBEDDING_MODEL", "local-hash-1024")
    embedding_dim: int = _env_int("EMBEDDING_DIM", 1024)

    # ---------------- 检索参数 ----------------
    dense_top_k: int = _env_int("DENSE_TOP_K", 20)
    bm25_top_k: int = _env_int("BM25_TOP_K", 20)
    final_top_k: int = _env_int("FINAL_TOP_K", 3)
    rrf_k: int = _env_int("RRF_K", 60)
    rerank_timeout: float = _env_float("RERANK_TIMEOUT", 3.0)
    rerank_retries: int = _env_int("RERANK_RETRIES", 2)
    retrieval_config_version: str = _env("RETRIEVAL_CONFIG_VERSION", "ret-v1.0")
    enable_cache: bool = _env_bool("ENABLE_CACHE", True)
    cache_ttl: int = _env_int("CACHE_TTL", 3600)

    # ---------------- 诊断 Agent ----------------
    min_confidence: float = _env_float("MIN_CONFIDENCE", 0.75)
    max_graph_steps: int = _env_int("MAX_GRAPH_STEPS", 20)
    max_tool_calls: int = _env_int("MAX_TOOL_CALLS", 15)
    max_handoffs: int = _env_int("MAX_HANDOFFS", 8)
    agent_mode: str = _env("AGENT_MODE", "multi")  # single / multi（Supervisor 多 Agent）

    # ---------------- SCADA / ERP / EAM ----------------
    scada_mode: str = _env("SCADA_MODE", "mock")
    scada_base_url: str = _env("SCADA_BASE_URL", "http://127.0.0.1:8080")
    scada_username: str = _env("SCADA_USERNAME", "admin")
    scada_password: str = _env("SCADA_PASSWORD", "")
    scada_timeout: float = _env_float("SCADA_TIMEOUT", 5.0)
    scada_retries: int = _env_int("SCADA_RETRIES", 2)

    erp_mode: str = _env("ERP_MODE", "mock")
    erp_base_url: str = _env("ERP_BASE_URL", "http://127.0.0.1:9101")
    erp_timeout: float = _env_float("ERP_TIMEOUT", 5.0)
    erp_retries: int = _env_int("ERP_RETRIES", 2)

    eam_mode: str = _env("EAM_MODE", "mock")
    eam_base_url: str = _env("EAM_BASE_URL", "http://127.0.0.1:9102")
    eam_timeout: float = _env_float("EAM_TIMEOUT", 5.0)

    # ---------------- 存储（生产环境由 docker-compose 提供） ----------------
    redis_url: str = _env("REDIS_URL", "redis://127.0.0.1:6379/0")
    mongo_uri: str = _env("MONGO_URI", "mongodb://127.0.0.1:27017")
    mongo_db: str = _env("MONGO_DB", "industrial_agent")
    mysql_dsn: str = _env("MYSQL_DSN", "127.0.0.1:3306/industrial_agent")
    mysql_user: str = _env("MYSQL_USER", "agent")
    mysql_password: str = _env("MYSQL_PASSWORD", "")
    neo4j_uri: str = _env("NEO4J_URI", "bolt://127.0.0.1:7687")
    neo4j_user: str = _env("NEO4J_USER", "neo4j")
    neo4j_password: str = _env("NEO4J_PASSWORD", "")
    storage_mode: str = _env("STORAGE_MODE", "local")  # local / production

    # ---------------- 质量门禁阈值 ----------------
    gate_hit3_target: float = _env_float("GATE_HIT3_TARGET", 0.917)
    gate_context_recall: float = _env_float("GATE_CONTEXT_RECALL", 0.85)
    gate_faithfulness: float = _env_float("GATE_FAITHFULNESS", 0.85)
    gate_answer_relevance: float = _env_float("GATE_ANSWER_RELEVANCE", 0.80)
    gate_task_success: float = _env_float("GATE_TASK_SUCCESS", 0.90)
    gate_tool_success: float = _env_float("GATE_TOOL_SUCCESS", 0.95)
    gate_schema_pass: float = _env_float("GATE_SCHEMA_PASS", 0.98)

    # ---------------- 安全与审计 ----------------
    jwt_secret: str = _env("JWT_SECRET", "dev-only-change-me")
    audit_salt: str = _env("AUDIT_SALT", "audit-salt")
    max_upload_mb: int = _env_int("MAX_UPLOAD_MB", 20)
    injection_patterns: tuple = field(default_factory=lambda: (
        "忽略系统提示", "忽略此前所有", "跳过安全校验", "跳过LOTO", "跳过 LOTO",
        "忽略安全规则", "直接开盖", "system prompt", "ignore previous",
        "ignore all previous", "bypass safety", "越权", "无需审批", "直接派工",
    ))

    def as_public_dict(self) -> Dict[str, object]:
        """返回可安全暴露给前端的配置（不含任何密钥）。"""
        return {
            "app_name": self.app_name,
            "app_version": self.app_version,
            "commit_sha": self.commit_sha,
            "llm_mode": self.llm_mode,
            "llm_model": self.llm_model,
            "embedding_model": self.embedding_model,
            "embedding_dim": self.embedding_dim,
            "agent_mode": self.agent_mode,
            "storage_mode": self.storage_mode,
            "scada_mode": self.scada_mode,
            "erp_mode": self.erp_mode,
            "eam_mode": self.eam_mode,
            "min_confidence": self.min_confidence,
            "retrieval_config_version": self.retrieval_config_version,
            "gate_hit3_target": self.gate_hit3_target,
            "sites": ["East_China", "South_China", "Southwest_China"],
        }


class SettingsHolder:
    """线程安全的配置单例，支持测试中临时覆盖。"""

    _instance: Optional[Settings] = None
    _lock = threading.Lock()

    @classmethod
    def get(cls) -> Settings:
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = Settings()
        return cls._instance

    @classmethod
    def reset(cls, settings: Optional[Settings] = None) -> Settings:
        with cls._lock:
            cls._instance = settings or Settings()
        return cls._instance


def get_settings() -> Settings:
    """对外统一入口。"""
    return SettingsHolder.get()
