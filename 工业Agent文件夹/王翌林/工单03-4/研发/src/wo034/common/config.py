# -*- coding: utf-8 -*-
"""工单03-4 全局配置。

设计原则
--------
1. 路径、站点编码、阈值统一收口在本文件，其他模块不硬编码魔法值。
2. MySQL / Redis / MongoDB / ERP / EAM 均通过环境变量接入；本机未部署时使用
   同语义降级实现（SQLite / 进程内 TTL / JSONL 集合 / MOCK 服务），并在
   ``storage_meta()`` 与每个接口响应里显式披露，绝不把 MOCK 伪装成真实系统。
3. 业务阈值（置信度门槛、评分权重、超时重试、TTL）配置化，便于验收调参。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict


def _env_float(key: str, default: float) -> float:
    try:
        return float(os.getenv(key, default))
    except Exception:
        return default


def _env_int(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, default))
    except Exception:
        return default


class Config:
    """进程级只读配置。"""

    BASE_DIR: Path = Path(__file__).resolve().parents[4]
    SRC_DIR: Path = BASE_DIR / "研发" / "src"
    CONFIG_DIR: Path = BASE_DIR / "研发" / "configs"
    CONTRACT_DIR: Path = BASE_DIR / "设计" / "contracts" / "tools"
    MIGRATION_DIR: Path = BASE_DIR / "部署" / "migrations"
    DATA_DIR: Path = BASE_DIR / "data"
    INPUT_DIR: Path = DATA_DIR / "inputs"
    STORE_DIR: Path = DATA_DIR / "store"
    LOG_DIR: Path = DATA_DIR / "logs"
    TRACE_DIR: Path = DATA_DIR / "traces"
    EVAL_DIR: Path = BASE_DIR / "优化" / "reports"
    KNOWLEDGE_DIR: Path = DATA_DIR / "knowledge"
    SNAPSHOT_DIR: Path = DATA_DIR / "snapshots"
    QUEUE_DIR: Path = DATA_DIR / "queues"
    DOC_DIR: Path = BASE_DIR / "设计" / "docs"

    WORKORDER_SCHEMA = BASE_DIR / "设计" / "configs" / "schema" / "workorder_schema.json"
    FEEDBACK_SCHEMA = BASE_DIR / "设计" / "configs" / "schema" / "feedback_schema.json"
    KNOWLEDGE_SCHEMA = BASE_DIR / "设计" / "configs" / "schema" / "knowledge_case_schema.json"
    SPARE_MOCK = CONFIG_DIR / "mock" / "erp_spare_mock.json"
    TECHNICIAN_MOCK = CONFIG_DIR / "mock" / "eam_technicians_mock.json"
    DIAGNOSIS_SAMPLE = CONFIG_DIR / "mock" / "diagnosis_err04.json"
    GOLDEN_TOOL_CASES = BASE_DIR / "测试" / "golden" / "tool_selection_cases.jsonl"
    GOLDEN_KNOWLEDGE = BASE_DIR / "测试" / "golden" / "knowledge_regression.jsonl"

    # 业务阈值
    CONFIDENCE_THRESHOLD: float = _env_float("WO034_CONFIDENCE_THRESHOLD", 0.75)
    SCORE_WEIGHTS: Dict[str, float] = {
        "skill": 0.4, "experience": 0.3, "workload": 0.2, "location": 0.1,
    }
    MAX_CANDIDATES: int = _env_int("WO034_MAX_CANDIDATES", 5)

    # ERP 工具：超时 / 重试 / 并发 / 缓存
    ERP_TIMEOUT_S: float = _env_float("WO034_ERP_TIMEOUT", 1.2)
    ERP_RETRIES: int = _env_int("WO034_ERP_RETRIES", 2)
    ERP_BACKOFF_MS: int = _env_int("WO034_ERP_BACKOFF_MS", 120)
    ERP_MAX_CONCURRENCY: int = _env_int("WO034_ERP_CONCURRENCY", 8)
    ERP_CACHE_TTL_S: int = _env_int("WO034_ERP_CACHE_TTL", 300)
    ERP_MOCK_LATENCY_MS: int = _env_int("WO034_ERP_LATENCY_MS", 30)

    # 存储
    MYSQL_HOST: str = os.getenv("WO034_MYSQL_HOST", "")
    MYSQL_PORT: int = _env_int("WO034_MYSQL_PORT", 3306)
    MYSQL_USER: str = os.getenv("WO034_MYSQL_USER", "root")
    MYSQL_PASSWORD: str = os.getenv("WO034_MYSQL_PASSWORD", "")
    MYSQL_DB: str = os.getenv("WO034_MYSQL_DB", "wo034_workorder")
    REDIS_URL: str = os.getenv("WO034_REDIS_URL", "")
    MONGO_URI: str = os.getenv("WO034_MONGO_URI", "")
    MONGO_DB: str = os.getenv("WO034_MONGO_DB", "wo034_workorder")

    # 服务
    API_HOST: str = os.getenv("WO034_API_HOST", "127.0.0.1")
    API_PORT: int = _env_int("WO034_API_PORT", 8034)
    KNOWLEDGE_REGRESSION_THRESHOLD: float = _env_float("WO034_KB_REGRESSION", 0.8)
    DEDUP_THRESHOLD: float = _env_float("WO034_DEDUP_THRESHOLD", 0.95)

    # 站点编码（EAM 用英文码，内部统一中文名）
    SITE_CODES: Dict[str, str] = {
        "华东": "East_China", "华南": "South_China", "西南": "Southwest_China",
    }
    SITE_NAMES: Dict[str, str] = {v: k for k, v in SITE_CODES.items()}

    @classmethod
    def ensure_dirs(cls) -> None:
        for d in (cls.INPUT_DIR, cls.STORE_DIR, cls.LOG_DIR, cls.TRACE_DIR,
                  cls.EVAL_DIR, cls.KNOWLEDGE_DIR, cls.SNAPSHOT_DIR, cls.QUEUE_DIR,
                  cls.DOC_DIR / "images", cls.KNOWLEDGE_DIR / "vectors",
                  cls.KNOWLEDGE_DIR / "graph", cls.KNOWLEDGE_DIR / "versions"):
            d.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
CONFIG.ensure_dirs()


def site_code(site: str) -> str:
    """中文基地名 -> EAM 英文编码（已是编码时原样返回）。"""
    if not site:
        return "UNKNOWN"
    return CONFIG.SITE_CODES.get(site, site)


def site_name(site: str) -> str:
    """EAM 英文编码 -> 中文基地名（已是中文时原样返回）。"""
    if not site:
        return "UNKNOWN"
    return CONFIG.SITE_NAMES.get(site, site)
