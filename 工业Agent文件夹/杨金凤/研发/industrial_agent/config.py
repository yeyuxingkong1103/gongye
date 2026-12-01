"""工业设备故障智能诊断 Agent —— 全局配置。

设计原则：零外部服务依赖即可运行；外部系统（SCADA/ERP/EAM/LLM）通过可插拔 Provider 接入，
默认使用明确标注 MOCK 的本地仿真实现，生产环境可通过环境变量切换为真实端点。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- 路径
ROOT = Path(__file__).resolve().parents[1]           # 研发/
WORKSPACE = ROOT.parent                                # 工业Agent/
DATA_DIR = ROOT / "data"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
INDEX_DIR = DATA_DIR / "index"
STATE_DIR = DATA_DIR / "state"

for _d in (DATA_DIR, INDEX_DIR, STATE_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class RetrievalConfig:
    """混合检索超参；配置版本号参与缓存键，配置变更自动失效旧缓存。"""
    version: str = "retrieval-v1.2.0"
    dense_top_k: int = 20
    bm25_top_k: int = 20
    rrf_k: int = 60
    final_top_k: int = 3
    reranker_timeout_s: float = 3.0
    reranker_retry: int = 2
    reranker_status: str = "online"          # online | offline(测试降级)
    graph_weight: float = 0.15
    cache_ttl_s: int = 300
    exact_code_boost: float = 5.0            # 故障码精确匹配保护权重


@dataclass
class AgentConfig:
    version: str = "agent-v1.0.0"
    confidence_threshold: float = 0.75       # 低于该值强制转人工
    high_risk_threshold: float = 0.90
    max_steps: int = 20
    max_tool_calls: int = 15
    max_handoffs: int = 8
    checkpoint_ttl_s: int = 1800
    loto_required_steps: tuple = (
        "停电", "验电", "放电", "挂接地线", "挂牌上锁",
    )


@dataclass
class ProvidersConfig:
    """外部系统 Provider：默认 mock，生产用 env 切换。"""
    scada: str = field(default_factory=lambda: env("SCADA_PROVIDER", "mock"))
    erp: str = field(default_factory=lambda: env("ERP_PROVIDER", "mock"))
    eam: str = field(default_factory=lambda: env("EAM_PROVIDER", "mock"))
    llm: str = field(default_factory=lambda: env("LLM_PROVIDER", "mock"))
    scada_base_url: str = field(default_factory=lambda: env("SCADA_BASE_URL", ""))
    erp_base_url: str = field(default_factory=lambda: env("ERP_BASE_URL", ""))
    eam_base_url: str = field(default_factory=lambda: env("EAM_BASE_URL", ""))
    llm_base_url: str = field(default_factory=lambda: env("LLM_BASE_URL", ""))

    @property
    def any_mock(self) -> bool:
        return any(v == "mock" for v in (self.scada, self.erp, self.eam, self.llm))


RETRIEVAL = RetrievalConfig()
AGENT = AgentConfig()
PROVIDERS = ProvidersConfig()

# 成本估算（示例单价，用于成本治理统计，非真实账单）
COST_PER_1K_INPUT = 0.004   # 元 / 1K input tokens
COST_PER_1K_OUTPUT = 0.016  # 元 / 1K output tokens
