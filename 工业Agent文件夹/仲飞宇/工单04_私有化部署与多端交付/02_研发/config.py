#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单04 全局配置与模型/量化/成本常量集中管理。
所有"数据不出内网"红线开关、版本信息、模型规格、量化参考数据均在此定义。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DeploymentConfig:
    """部署级不可变配置：版本、镜像、网络红线、监控端点。"""

    version: str = "v1.0.0"
    commit_sha: str = "1a2b3c4e5f6a7b8c"
    image_tag: str = "agent-diag:v1.0.0-g1a2b3c4"
    # 红线：禁止把生产数据发往外部模型 API，永不为 True（教学演示亦如此）
    allow_external_api: bool = False
    api_base: str = "https://agent.internal.corp"
    vllm_center_url: str = "http://vllm-center:8000/v1"
    vllm_edge_url: str = "http://vllm-edge:8000/v1"
    redis_url: str = "redis://redis:6379/0"
    demonstration_mode: bool = True  # 无 GPU/Mock 环境标识，报告中须显式标注


@dataclass(frozen=True)
class ModelSpec:
    """模型规格：名称、角色、精度、显存、千 Token 价格、上下文长度。"""

    name: str
    role: str
    precision: str
    vram_gb: float
    price_per_1k: float   # 相对成本单位（演示用），非真实计费
    max_context: int


# 模型注册表：中心 72B / 边缘 14B、7B，以及选型论证对照模型
MODELS: dict[str, ModelSpec] = {
    "qwen72b-center": ModelSpec("qwen72b-center", "center", "FP8", 72.0, 0.0100, 32768),
    "qwen14b-edge": ModelSpec("qwen14b-edge", "edge_balanced", "INT4", 9.8, 0.0015, 16384),
    "qwen7b-edge": ModelSpec("qwen7b-edge", "edge_offline", "INT4", 5.2, 0.0008, 8192),
    "deepseek-v3": ModelSpec("deepseek-v3", "candidate", "FP8", 80.0, 0.0080, 32768),
    "glm-4-9b": ModelSpec("glm-4-9b", "candidate", "INT4", 7.0, 0.0020, 16384),
}

# 选型四维权重：准确率 / 时延 / Token 成本 / 私有化难度
SELECTION_WEIGHTS: dict[str, float] = {
    "accuracy": 0.40,
    "latency": 0.25,
    "cost": 0.20,
    "privacy": 0.15,
}

# 量化参考数据：来自公开资料与算法估算，标注 DEMO，严禁冒充实测。
# 接入真实 GPU 后由 QuantizationBenchmark.measure() 覆盖。
QUANTIZATION_DEMO: dict[str, dict[str, Any]] = {
    "FP16": {"vram_gb": 144.0, "tokens_per_s": 22.0, "accuracy": 0.932,
             "first_token_ms": 620, "source": "DEMO/公开资料估算（非实测）"},
    "FP8":  {"vram_gb": 72.0,  "tokens_per_s": 38.0, "accuracy": 0.928,
             "first_token_ms": 410, "source": "DEMO/公开资料估算（非实测）"},
    "INT4": {"vram_gb": 38.0,  "tokens_per_s": 56.0, "accuracy": 0.906,
             "first_token_ms": 305, "source": "DEMO/公开资料估算（非实测）"},
}

# 量化不得丢失的工业短代码（安全红线 + 保真校验基线）
CRITICAL_CODES: tuple[str, ...] = ("ERR04", "ERR02", "KM1", "QF2")

# 灰度放行门槛（P1-7）：每阶段指标达标才进入下一阶段
GRAY_GATES: dict[str, float] = {
    "min_accuracy": 0.85,      # 诊断准确率下限
    "max_p95_ms": 2000.0,      # p95 时延上限
    "max_cost_per_req": 0.02,  # 单请求 Token 成本上限
    "min_cache_hit_rate": 0.15,
}
GRAY_STAGES: tuple[int, ...] = (5, 50, 100)


class ConfigProvider:
    """配置访问封装：集中校验红线、读取模型规格与灰度门槛。"""

    def __init__(self, cfg: DeploymentConfig | None = None) -> None:
        """初始化，缺省使用全局部署配置。"""
        self.cfg = cfg or DeploymentConfig()

    def get_model(self, name: str) -> ModelSpec:
        """按名称返回模型规格；不存在时抛 KeyError。"""
        if name not in MODELS:
            raise KeyError(f"未注册的模型: {name}")
        return MODELS[name]

    def assert_no_external_api(self) -> bool:
        """校验数据不出内网红线；若被改为允许外联则抛出异常。"""
        if self.cfg.allow_external_api:
            raise PermissionError("红线违规：禁止把生产数据发送到外部模型 API")
        return True

    def gray_gates(self) -> dict[str, float]:
        """返回灰度阶段指标门槛副本，防止外部意外修改全局常量。"""
        return dict(GRAY_GATES)

    def summary(self) -> dict[str, Any]:
        """返回配置摘要，供健康检查接口与截图渲染使用。"""
        return {
            "version": self.cfg.version,
            "image_tag": self.cfg.image_tag,
            "commit_sha": self.cfg.commit_sha,
            "allow_external_api": self.cfg.allow_external_api,
            "demonstration_mode": self.cfg.demonstration_mode,
            "registered_models": len(MODELS),
        }
