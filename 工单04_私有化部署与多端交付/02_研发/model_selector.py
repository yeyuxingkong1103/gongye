#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：模型选型对比矩阵与中心-边缘任务路由。
对 Qwen-72B / DeepSeek / GLM / 边缘轻量模型在准确率、时延、Token 成本、
私有化难度四维打分，并给出"为什么选"的结论；同时负责请求复杂度路由。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config import SELECTION_WEIGHTS


@dataclass(frozen=True)
class ModelScore:
    """单个模型的四维评分记录（满分 10，越高越好）。"""

    name: str
    accuracy: float
    latency: float
    cost: float
    privacy: float

    def as_dict(self) -> dict[str, Any]:
        """转换为可序列化字典，供 API 与报告使用。"""
        return {
            "name": self.name,
            "scores": {"accuracy": self.accuracy, "latency": self.latency,
                       "cost": self.cost, "privacy": self.privacy},
        }


@dataclass(frozen=True)
class RouteDecision:
    """路由决策结果：目标模型 + 复杂度 + 原因。"""

    model: str
    complexity: float
    reason: str


class ModelSelector:
    """模型选型矩阵计算器 + 中心-边缘任务分配器。

    既用于答辩论证（给出加权得分与选型结论），也用于运行时路由
    （按输入长度、是否多源融合、是否含故障代码决定中心或边缘）。
    """

    # 选型矩阵原始评分：来源为工单03验收 + 公开评测，教学演示固定值
    SCORES: tuple[ModelScore, ...] = (
        ModelScore("qwen72b-center", 9.2, 6.5, 5.0, 8.5),
        ModelScore("deepseek-v3", 9.0, 6.0, 7.0, 6.0),
        ModelScore("glm-4-9b", 7.5, 8.0, 8.5, 8.0),
        ModelScore("qwen14b-edge", 7.8, 8.5, 9.0, 9.0),
        ModelScore("qwen7b-edge", 6.8, 9.5, 9.5, 9.5),
    )
    # 运行角色映射：中心 / 均衡边缘 / 弱网兜底
    ROLES: dict[str, str] = {
        "qwen72b-center": "center",
        "qwen14b-edge": "edge_balanced",
        "qwen7b-edge": "edge_offline",
    }

    def __init__(self, weights: dict[str, float] | None = None) -> None:
        """初始化权重，缺省使用全局四维权重。"""
        self.weights = dict(weights or SELECTION_WEIGHTS)
        total = sum(self.weights.values())
        # 归一化，保证加权总分始终落在 0~10
        self.weights = {k: v / total for k, v in self.weights.items()}

    def weighted_score(self, score: ModelScore) -> float:
        """按四维权重计算单个模型加权总分（保留 2 位小数）。"""
        raw = (score.accuracy * self.weights["accuracy"]
               + score.latency * self.weights["latency"]
               + score.cost * self.weights["cost"]
               + score.privacy * self.weights["privacy"])
        return round(raw, 2)

    def matrix(self) -> list[dict[str, Any]]:
        """返回完整选型矩阵：含分数、加权总分、角色，按总分降序。"""
        rows: list[dict[str, Any]] = []
        for s in self.SCORES:
            row = s.as_dict()
            row["weighted"] = self.weighted_score(s)
            row["selected_as"] = self.ROLES.get(s.name)
            rows.append(row)
        return sorted(rows, key=lambda r: r["weighted"], reverse=True)

    def conclusion(self) -> str:
        """给出选型结论，回应"不能只会调 API，要解释为什么选"。"""
        return ("中心选 qwen72b-center（准确率 9.2 最高，负责复杂多源融合诊断）；"
                "边缘选 qwen14b-edge（时延/成本/私有化三维领先）与 qwen7b-edge"
                "（弱网离线兜底）；DeepSeek 私有化难度偏高、GLM 准确率不足，列为对照。")

    def complexity(self, query: str, context: dict[str, Any] | None = None) -> float:
        """计算请求复杂度 0~10：长度、证据源数量、是否含故障代码。"""
        ctx = context or {}
        # 输入越长、证据源越多，越需要中心大模型的多源融合能力
        length_score = min(len(query) / 60.0, 4.0)
        source_score = min(len(ctx.get("sources", [])) * 0.8, 3.0)
        code_score = 2.5 if any(c in query for c in ("ERR04", "ERR02", "KM1", "QF2")) else 0.5
        return round(min(length_score + source_score + code_score, 10.0), 2)

    def route(self, query: str, context: dict[str, Any] | None = None,
              edge_healthy: bool = True, cache_hit: bool = False) -> RouteDecision:
        """中心-边缘任务分配：简单/弱网/命中走边缘，复杂或边缘故障走中心。"""
        c = self.complexity(query, context)
        if cache_hit:
            return RouteDecision("qwen7b-edge", c, "缓存命中，由边缘轻量模型直接应答")
        if not edge_healthy:
            return RouteDecision("qwen72b-center", c, "边缘健康检查失败，降级回退中心模型")
        if c < 3.0:
            return RouteDecision("qwen7b-edge", c, f"复杂度={c} 低，时延优先走边缘7B")
        if c < 6.0:
            return RouteDecision("qwen14b-edge", c, f"复杂度={c} 中，均衡走边缘14B")
        return RouteDecision("qwen72b-center", c, f"复杂度={c} 高，精度优先走中心72B")
