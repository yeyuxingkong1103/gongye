"""全局配置。

所有路径、超参、开关集中在此，支持用环境变量覆盖，便于同一份代码
在「开发态（Mock）」与「生产态（真实模型/数据库）」之间切换。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


# 项目根目录 = 本文件所在目录的上一级
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
KB_DIR = DATA_DIR / "kb"            # 知识库（Markdown 资产）
OUTPUT_DIR = ROOT_DIR / "outputs"   # 运行产物（评测、Trace、截图等）


def _env_bool(name: str, default: bool = False) -> bool:
    """读取布尔型环境变量，兼容 1/true/yes。"""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    """读取整型环境变量，解析失败时回退默认值。"""
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    """不可变配置对象（frozen=True 防止运行期被意外篡改）。"""

    # ---- 基础路径 ----
    root_dir: Path = ROOT_DIR
    kb_dir: Path = KB_DIR
    output_dir: Path = OUTPUT_DIR

    # ---- 向量化 ----
    embedding_dim: int = 1024            # 工业中文向量维度，对齐 bge-large-zh
    embedding_backend: str = os.getenv("FARMIND_EMBED_BACKEND", "hash")  # hash | bge

    # ---- 分块 ----
    fixed_chunk_size: int = 500          # 工单02 通用固定切块大小
    fixed_chunk_overlap: int = 50
    child_chunk_size: int = 320          # Parent-Child 的 Child 粒度
    parent_chunk_size: int = 1400        # Parent 上下文补全粒度

    # ---- 检索 ----
    dense_top_k: int = 20                # 双路召回深度
    final_top_k: int = 3                 # 最终 Top-3
    rrf_k: int = 60                      # RRF 平滑常数
    reranker_timeout_s: float = 3.0      # 重排超时
    reranker_max_retry: int = 2
    graph_weight: float = 0.35           # 图谱证据融合权重

    # ---- Agent ----
    confidence_threshold: float = 0.75   # 低于该值转人工
    max_agent_steps: int = 20
    max_tool_calls: int = 15
    max_handoff: int = 8
    scada_timeout_s: float = 5.0
    scada_max_retry: int = 2

    # ---- 外部系统（真实环境通过环境变量注入） ----
    llm_base_url: str = os.getenv("FARMIND_LLM_BASE_URL", "")
    llm_api_key: str = os.getenv("FARMIND_LLM_API_KEY", "")
    llm_model: str = os.getenv("FARMIND_LLM_MODEL", "Qwen2.5-72B-Instruct")
    scada_base_url: str = os.getenv("FARMIND_SCADA_BASE_URL", "")
    erp_base_url: str = os.getenv("FARMIND_ERP_BASE_URL", "")
    eam_base_url: str = os.getenv("FARMIND_EAM_BASE_URL", "")

    # ---- 运行开关 ----
    mock_mode: bool = _env_bool("FARMIND_MOCK", True)  # 默认走 Mock，离线可跑
    random_seed: int = _env_int("FARMIND_SEED", 42)

    # ---- 存储（开发态用文件模拟） ----
    storage_dir: Path = OUTPUT_DIR / "storage"

    def ensure_dirs(self) -> None:
        """确保运行期需要的目录存在（幂等）。"""
        for p in (self.output_dir, self.storage_dir):
            p.mkdir(parents=True, exist_ok=True)

    def as_dict(self) -> dict:
        """转为可序列化字典（Path 转 str），用于日志与接口回显。"""
        out = {}
        for key, val in self.__dict__.items():
            out[key] = str(val) if isinstance(val, Path) else val
        return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局唯一配置实例（缓存，避免重复构造）。"""
    settings = Settings()
    settings.ensure_dirs()
    return settings
