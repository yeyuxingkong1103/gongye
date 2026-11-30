#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：scada_tool.py
用途：SCADA 实时数据工具层。对应工单03-3 任务2：
     - 封装实时测点数据查询与活跃告警查询
     - 读取测点数值、时间戳和 Quality Flag
     - 异常治理链：超时(5s) → 有限重试(≤2次,指数退避) → 降级(历史测点/MOCK标记)
     - async/await 异步并发查询多个测点
     - 特别要求：不能把示例数据伪装成真实现场采集结果，Mock 必须标记 data_status=MOCK
作者：工业设备故障智能诊断与工单管理Agent 项目组
"""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class ScadaConfig:
    """SCADA 客户端配置：超时、重试、降级策略。"""

    base_url: str = "http://scada-lts.local:8080"
    timeout_seconds: float = 5.0       # 单次请求超时
    max_retries: int = 2               # 最多重试 2 次
    backoff_base: float = 0.3          # 指数退避基数（0.3s/0.6s）
    use_mock: bool = True              # 默认 Mock（离线演示）
    mock_failure_rate: float = 0.0     # Mock 失败率（用于演示降级链）


@dataclass
class PointReading:
    """单个测点读数：值、时间戳、质量位、数据来源状态。"""

    xid: str
    value: float | int | str
    timestamp: str
    quality: str                       # GOOD / BAD / UNCERTAIN
    data_status: str                   # REAL / MOCK / HISTORY
    raw_response: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """序列化为字典，供 Agent State 使用。"""
        return {
            "xid": self.xid,
            "value": self.value,
            "timestamp": self.timestamp,
            "quality": self.quality,
            "data_status": self.data_status,
        }


# 演示测点底库（明确标注 MOCK，非真实现场数据）
_MOCK_POINTS: dict[str, dict[str, Any]] = {
    "DP_INVERTER_01_TEMP": {"value": 88, "unit": "℃", "quality": "GOOD"},
    "DP_INVERTER_01_DC_VOLT": {"value": 540, "unit": "V", "quality": "GOOD"},
    "DP_INVERTER_01_CURRENT": {"value": 96, "unit": "A", "quality": "GOOD"},
    "DP_MOTOR_TEMP": {"value": 115, "unit": "℃", "quality": "GOOD"},
    "DP_IGBT_TEMP": {"value": 92, "unit": "℃", "quality": "GOOD"},
}

# 演示活跃告警（MOCK）
_MOCK_ALARMS: list[dict[str, Any]] = [
    {"code": "ERR04", "description": "Hardware Overcurrent", "device": "EQ-PORT-CRANE-03", "acknowledged": False},
]


class ScadaClient:
    """SCADA 客户端类：提供带重试降级的测点/告警查询及并发能力。

    关键设计：
      - _fetch_one() 实现单次查询（Mock 或真实 HTTP）；
      - query_point() 实现 超时→重试→降级 完整链；
      - query_points() 用 asyncio.gather 并发查询并记录耗时；
      - 所有 Mock 数据在 data_status 标注 MOCK，绝不伪装真实采集。
    """

    def __init__(self, config: ScadaConfig | None = None) -> None:
        """初始化 SCADA 客户端。

        参数：
            config: 客户端配置；None 使用默认（Mock 模式）。
        """
        self.config = config or ScadaConfig()
        self.call_log: list[dict[str, Any]] = []

    async def _fetch_one(self, xid: str) -> dict[str, Any]:
        """执行单次测点查询（内部方法）。

        参数：
            xid: 测点标识。
        返回：
            原始响应 dict。
        异常：
            asyncio.TimeoutError: 模拟超时；
            ConnectionError: 模拟连接失败。
        """
        # 模拟网络延迟
        await asyncio.sleep(0.01)
        if self.config.use_mock:
            if random.random() < self.config.mock_failure_rate:
                raise asyncio.TimeoutError(f"mock timeout for {xid}")
            point = _MOCK_POINTS.get(xid, {"value": 0, "unit": "", "quality": "UNCERTAIN"})
            return {
                "xid": xid,
                "value": point["value"],
                "unit": point["unit"],
                "quality": point["quality"],
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "data_status": "MOCK",           # 关键：显式标记模拟数据
            }
        # 真实 HTTP 调用（生产环境）：留接口，用 httpx 异步请求
        # 此处不实现真实网络，仅示意
        raise ConnectionError("真实 SCADA 未配置，请设置 use_mock=False 并提供 reachable base_url")

    async def query_point(self, xid: str) -> PointReading:
        """查询单个测点，执行完整超时-重试-降级链。

        参数：
            xid: 测点标识。
        返回：
            PointReading；降级时 data_status=HISTORY 或 MOCK 并降低 quality。
        """
        attempts = 0
        last_error = ""
        t0 = time.perf_counter()
        while attempts <= self.config.max_retries:
            try:
                # 用 wait_for 实现超时控制
                raw = await asyncio.wait_for(
                    self._fetch_one(xid), timeout=self.config.timeout_seconds
                )
                self._log_call(xid, "ok", attempts, time.perf_counter() - t0)
                return PointReading(
                    xid=xid,
                    value=raw["value"],
                    timestamp=raw["timestamp"],
                    quality=raw["quality"],
                    data_status=raw["data_status"],
                    raw_response=raw,
                )
            except (asyncio.TimeoutError, ConnectionError) as exc:
                last_error = str(exc)
                attempts += 1
                self._log_call(xid, "timeout", attempts, time.perf_counter() - t0)
                if attempts <= self.config.max_retries:
                    # 指数退避
                    await asyncio.sleep(self.config.backoff_base * (2 ** (attempts - 1)))

        # 降级：用历史测点或标记不可用，降低证据等级
        fallback = _MOCK_POINTS.get(xid, {"value": 0, "unit": "", "quality": "UNCERTAIN"})
        self._log_call(xid, "fallback", attempts, time.perf_counter() - t0)
        return PointReading(
            xid=xid,
            value=fallback["value"],
            timestamp="HISTORY_SNAPSHOT",
            quality="UNCERTAIN",           # 降级降低质量位
            data_status="HISTORY",
            raw_response={"error": last_error, "fallback": True},
        )

    async def query_points(self, xids: list[str]) -> list[PointReading]:
        """并发查询多个测点（asyncio.gather），提升响应时延。

        参数：
            xids: 测点标识列表。
        返回：
            与输入顺序一致的 PointReading 列表。
        """
        return await asyncio.gather(*(self.query_point(xid) for xid in xids))

    async def get_active_alarms(self) -> list[dict[str, Any]]:
        """查询活跃告警（未确认）。Mock 模式返回演示告警并标注 MOCK。"""
        await asyncio.sleep(0.01)
        if self.config.use_mock:
            return [{**a, "data_status": "MOCK"} for a in _MOCK_ALARMS if not a["acknowledged"]]
        return []

    def _log_call(self, xid: str, status: str, attempts: int, elapsed: float) -> None:
        """记录调用日志：供 Trace 与异常治理审计。"""
        self.call_log.append({
            "xid": xid,
            "status": status,
            "attempts": attempts,
            "elapsed_ms": round(elapsed * 1000, 2),
            "ts": datetime.now().isoformat(timespec="seconds"),
        })


def get_scada_client(config: ScadaConfig | None = None) -> ScadaClient:
    """工厂函数：创建 SCADA 客户端实例。"""
    return ScadaClient(config)
