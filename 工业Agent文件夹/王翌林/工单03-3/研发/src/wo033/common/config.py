# -*- coding: utf-8 -*-
"""工单03-3 全局配置：路径、模型、存储、成本与 Agent 配置加载。

设计原则
--------
1. Agent 图/委派规则/步数上限放在 ``configs/agent/*.yaml``，配置文本 SHA-1 作为
   ``config_version``，与诊断结果、Trace、评测报告一同归档，保证可复现。
2. Prompt、JSON Schema、Few-shot 全部纳入 Git；Prompt 版本号 = 文件名 + 内容 SHA-1。
3. Redis / MongoDB / MySQL / SCADA-LTS 通过环境变量接入；本机未部署时使用同语义
   降级适配器（内存 TTL / JSONL / SQLite / MOCK SCADA），并在 ``storage_meta.json``
   中显式披露，绝不把 MOCK 数据伪装为真实采集。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Dict

import yaml


class Config:
    """进程级只读配置。"""

    BASE_DIR: Path = Path(__file__).resolve().parents[4]
    SRC_DIR: Path = BASE_DIR / "研发" / "src"
    CONFIG_DIR: Path = BASE_DIR / "研发" / "configs"
    DATA_DIR: Path = BASE_DIR / "data"
    INPUT_DIR: Path = BASE_DIR / "研发" / "assets" / "inputs"
    EVAL_DIR: Path = BASE_DIR / "优化" / "reports"
    GRAPH_DIR: Path = BASE_DIR / "研发" / "assets" / "graph"
    SCADA_DIR: Path = DATA_DIR / "scada"
    MEMORY_DIR: Path = DATA_DIR / "memory"
    STORE_DIR: Path = DATA_DIR / "store"
    TRACE_DIR: Path = DATA_DIR / "traces"
    LOG_DIR: Path = DATA_DIR / "logs"
    DOC_DIR: Path = BASE_DIR / "设计" / "docs"

    CHUNKS = INPUT_DIR / "chunks_anchor.jsonl"
    VECTORS = INPUT_DIR / "vectors_anchor.npz"
    GOLDEN_SET = BASE_DIR / "测试" / "golden" / "golden_qa_v1.jsonl"
    GRAPH_FILE = GRAPH_DIR / "graph.json"
    SAFETY_RULES = CONFIG_DIR / "safety" / "electrical_safety_rules.json"
    SAFETY_SOURCE = BASE_DIR / "设计" / "data" / "safety_rules_source.md"
    DIAGNOSIS_SCHEMA = BASE_DIR / "设计" / "configs" / "schema" / "diagnosis_schema.json"

    # 03-2 增强 RAG：优先环境变量，其次同级工单目录
    WO032_SRC: str = os.getenv(
        "WO033_WO032_SRC",
        str((BASE_DIR.parent / "工单03-2" / "研发" / "src").resolve()),
    )

    # 模型（离线默认 MockLLM，可切 OpenAI 兼容端点/ vLLM）
    LLM_BACKEND: str = os.getenv("WO033_LLM_BACKEND", "mock")  # mock / openai
    LLM_BASE_URL: str = os.getenv("WO033_LLM_BASE_URL", "")
    LLM_API_KEY: str = os.getenv("WO033_LLM_API_KEY", "")
    LLM_MODEL: str = os.getenv("WO033_LLM_MODEL", "mock-industrial-diagnosis-v1")
    LLM_TIMEOUT_S: float = float(os.getenv("WO033_LLM_TIMEOUT", "30"))
    LLM_GUIDED: bool = os.getenv("WO033_LLM_GUIDED", "1") == "1"

    # 存储
    REDIS_URL: str = os.getenv("WO033_REDIS_URL", "")
    MONGO_URI: str = os.getenv("WO033_MONGO_URI", "")
    MONGO_DB: str = os.getenv("WO033_MONGO_DB", "wo033_agent")
    MYSQL_HOST: str = os.getenv("WO033_MYSQL_HOST", "")
    MYSQL_PORT: int = int(os.getenv("WO033_MYSQL_PORT", "3306"))
    MYSQL_USER: str = os.getenv("WO033_MYSQL_USER", "root")
    MYSQL_PASSWORD: str = os.getenv("WO033_MYSQL_PASSWORD", "")
    MYSQL_DB: str = os.getenv("WO033_MYSQL_DB", "wo033_memory")
    SESSION_TTL_S: int = int(os.getenv("WO033_SESSION_TTL", "1800"))
    EPISODIC_RETENTION_DAYS: int = int(os.getenv("WO033_EPISODIC_RETENTION_DAYS", "30"))

    # SCADA-LTS（为空则 MOCK）
    SCADA_URL: str = os.getenv("WO033_SCADA_URL", "")
    SCADA_USER: str = os.getenv("WO033_SCADA_USER", "")
    SCADA_PASSWORD: str = os.getenv("WO033_SCADA_PASSWORD", "")
    SCADA_TIMEOUT_S: float = float(os.getenv("WO033_SCADA_TIMEOUT", "5"))
    SCADA_RETRIES: int = int(os.getenv("WO033_SCADA_RETRIES", "2"))
    SCADA_BACKOFF_MS: int = int(os.getenv("WO033_SCADA_BACKOFF_MS", "200"))

    # 成本估算（元 / 千 Token；MockLLM 用等价口径，真实模型可覆盖）
    COST_PER_1K = {
        "input": float(os.getenv("WO033_COST_INPUT", "0.0020")),
        "output": float(os.getenv("WO033_COST_OUTPUT", "0.0080")),
        "embedding": float(os.getenv("WO033_COST_EMBED", "0.0005")),
        "retrieval": float(os.getenv("WO033_COST_RETRIEVAL", "0.0008")),
    }

    # 推理预算（硬约束，写入状态并在超限时转人工）
    MAX_STEPS: int = 20
    MAX_TOOL_CALLS: int = 15
    MAX_HANDOFFS: int = 8
    CONFIDENCE_THRESHOLD: float = 0.75

    @classmethod
    def ensure_dirs(cls) -> None:
        for d in (cls.EVAL_DIR, cls.SCADA_DIR, cls.MEMORY_DIR, cls.STORE_DIR,
                  cls.TRACE_DIR, cls.LOG_DIR, cls.DOC_DIR / "images"):
            d.mkdir(parents=True, exist_ok=True)


CONFIG = Config()
CONFIG.ensure_dirs()

_CONFIG_CACHE: Dict[str, Dict] = {}


def load_yaml(path: Path) -> Dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_agent_config(name: str = "single") -> Dict:
    """加载 ``configs/agent/<name>.yaml`` 并注入内容哈希版本号。"""
    key = f"agent:{name}"
    if key in _CONFIG_CACHE:
        return _CONFIG_CACHE[key]
    path = CONFIG.CONFIG_DIR / "agent" / f"{name}.yaml"
    text = path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text) or {}
    cfg["config_name"] = name
    cfg["config_version"] = f"wo033-{name}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"
    cfg["config_path"] = str(path)
    _CONFIG_CACHE[key] = cfg
    return cfg


def prompt_info(version: str = "v1") -> Dict:
    """返回 Prompt 文件路径、内容哈希、Token 近似值。"""
    mapping = {"v1": "diagnosis_v1.md", "v2": "diagnosis_v2_compressed.md"}
    path = CONFIG.CONFIG_DIR / "prompts" / mapping.get(version, "diagnosis_v1.md")
    text = path.read_text(encoding="utf-8")
    return {
        "version": f"diagnosis-prompt-{version}",
        "file": str(path.relative_to(CONFIG.BASE_DIR)),
        "sha1": hashlib.sha1(text.encode("utf-8")).hexdigest(),
        "text": text,
        "chars": len(text),
    }


def schema_info() -> Dict:
    text = CONFIG.DIAGNOSIS_SCHEMA.read_text(encoding="utf-8")
    return {"file": str(CONFIG.DIAGNOSIS_SCHEMA.relative_to(CONFIG.BASE_DIR)),
            "sha1": hashlib.sha1(text.encode("utf-8")).hexdigest()}
