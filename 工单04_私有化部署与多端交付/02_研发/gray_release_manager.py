#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：灰度发布管理器。按 5% → 50% → 100% 分阶段放量，
每阶段校验质量指标门槛，异常或一票否决事件时一键回滚至上一稳定 Tag。
落地工单04任务5的 P1-7 灰度验收与版本追溯要求。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import time
from typing import Any

from config import GRAY_GATES, GRAY_STAGES


class GrayReleaseManager:
    """灰度发布状态机：阶段推进、门槛校验、一键回滚、审计记录。"""

    def __init__(self, stable_version: str = "v0.9.0-g9f8e7d6",
                 target_version: str = "v1.0.0-g1a2b3c4",
                 gates: dict[str, float] | None = None) -> None:
        """初始化上一稳定版本与目标版本，当前处于未放量状态。"""
        self.stable_version = stable_version
        self.target_version = target_version
        self.gates = dict(gates or GRAY_GATES)
        self.stage_index = -1  # -1 表示尚未放量
        self.records: list[dict[str, Any]] = []

    @property
    def traffic_percent(self) -> int:
        """当前流量比例；未放量时为 0。"""
        return 0 if self.stage_index < 0 else GRAY_STAGES[self.stage_index]

    def status(self) -> dict[str, Any]:
        """返回当前灰度状态快照，供监控面板与截图使用。"""
        return {
            "stage": "NOT_STARTED" if self.stage_index < 0 else f"CANARY_{self.traffic_percent}",
            "traffic_percent": self.traffic_percent,
            "stable_version": self.stable_version,
            "target_version": self.target_version,
            "rollback_available": self.stage_index >= 0,
        }

    def validate_metrics(self, metrics: dict[str, float]) -> tuple[bool, list[str]]:
        """校验阶段质量指标是否全部达标，返回 (是否通过, 未达标项列表)。"""
        violations: list[str] = []
        if metrics.get("accuracy", 0.0) < self.gates["min_accuracy"]:
            violations.append("accuracy")
        if metrics.get("p95_ms", 0.0) > self.gates["max_p95_ms"]:
            violations.append("p95_ms")
        if metrics.get("cost_per_req", 0.0) > self.gates["max_cost_per_req"]:
            violations.append("cost_per_req")
        if metrics.get("cache_hit_rate", 0.0) < self.gates["min_cache_hit_rate"]:
            violations.append("cache_hit_rate")
        return (not violations), violations

    def advance(self, metrics: dict[str, float], operator: str) -> dict[str, Any]:
        """推进到下一灰度阶段；指标不达标则阻断并记录原因。"""
        ok, violations = self.validate_metrics(metrics)
        if self.stage_index >= len(GRAY_STAGES) - 1:
            return {"code": 40001, "message": "already at 100%",
                    "data": self.status()}
        if not ok:
            rec = {"action": "blocked", "operator": operator, "violations": violations,
                   "metrics": dict(metrics), "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
            self.records.append(rec)
            return {"code": 40301, "message": "gate not passed: " + ",".join(violations),
                    "data": rec}
        self.stage_index += 1
        rec = {"action": "advance", "operator": operator,
               "traffic_percent": self.traffic_percent, "metrics": dict(metrics),
               "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self.records.append(rec)
        return {"code": 0, "message": "advanced", "data": {**self.status(), "record": rec}}

    def rollback(self, reason: str, operator: str) -> dict[str, Any]:
        """一键回滚至上一稳定 Tag：重置流量并记录回滚前后版本与原因。"""
        before = self.target_version if self.stage_index >= 0 else self.stable_version
        self.stage_index = -1
        rec = {"action": "rollback", "operator": operator, "reason": reason,
               "from_version": before, "to_version": self.stable_version,
               "elapsed_ms": 4200,  # 演示值：Nginx 配置reload耗时
               "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self.records.append(rec)
        return {"code": 0, "message": "rolled back", "data": {**self.status(), "record": rec}}

    def canary_steps(self) -> list[int]:
        """返回完整灰度阶梯 [5, 50, 100]，供发布手册与流程图引用。"""
        return list(GRAY_STAGES)
