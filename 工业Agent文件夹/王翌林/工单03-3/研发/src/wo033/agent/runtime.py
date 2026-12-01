# -*- coding: utf-8 -*-
"""Agent 运行时容器：装配 RAG / SCADA / 记忆 / LLM / 安全 / 缓存 / Trace 依赖。"""
from __future__ import annotations

from typing import Dict, Optional

from ..common.cache_router import CacheManager
from ..common.compress import PromptCompressor
from ..common.config import CONFIG, load_agent_config, prompt_info, schema_info
from ..common.llm import BaseLLM, build_llm
from ..common.schema_guard import SchemaGuard
from ..common.stores import storage_meta
from ..common.utils import git_sha
from ..evidence.confidence import ConfidenceScorer
from ..evidence.fusion import EvidenceFusion
from ..memory.manager import MemoryManager
from ..rag.adapter import RagAdapter
from ..safety.injection_guard import InjectionGuard
from ..safety.validator import SafetyValidator
from ..scada.service import ScadaService


class AgentRuntime:
    """一次进程内共享的重依赖；State 中只放可序列化数据。"""

    def __init__(self, config_name: str = "single", rag_backend: str = "auto",
                 scada_mode: str = "auto", scada_scenario: str = "err04_overheat",
                 memory: Optional[MemoryManager] = None) -> None:
        self.config = load_agent_config(config_name)
        self.config_name = config_name
        self.compressor = PromptCompressor()
        self.cache = CacheManager()
        self.guard = InjectionGuard()
        self.safety = SafetyValidator()
        self.schema = SchemaGuard()
        self.llm: BaseLLM = build_llm()
        self.rag = RagAdapter(force_local=(rag_backend == "local"))
        self.scada = ScadaService(mode=scada_mode, scenario=scada_scenario)
        self.memory = memory or MemoryManager()
        self.confidence = ConfidenceScorer(weights=self.config.get("confidence_weights"),
                                           threshold=float(self.config.get(
                                               "confidence_threshold", CONFIG.CONFIDENCE_THRESHOLD)))
        self.fusion = EvidenceFusion()
        self.prompt_version = (self.config.get("prompts") or {}).get("version", "v1")
        self.prompt = prompt_info(self.prompt_version)
        self.schema_meta = schema_info()
        self.commit_sha = git_sha(CONFIG.BASE_DIR)
        self.storage_meta = storage_meta()

    def info(self) -> Dict:
        return {
            "config_name": self.config_name, "config_version": self.config["config_version"],
            "prompt": {k: self.prompt[k] for k in ("version", "file", "sha1")},
            "schema": self.schema_meta, "commit_sha": self.commit_sha,
            "llm": {"backend": self.llm.name, "model": CONFIG.LLM_MODEL,
                    "guided": CONFIG.LLM_GUIDED},
            "rag_backend": self.rag.backend, "compress": self.compressor.backend,
            "scada_mode": self.scada.client.mode,
            "storage": self.storage_meta,
            "budget": {"max_steps": self.config.get("max_steps", 20),
                       "max_tool_calls": self.config.get("max_tool_calls", 15)},
        }
