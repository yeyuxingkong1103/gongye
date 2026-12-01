# -*- coding: utf-8 -*-
"""服务容器：进程内单例装配，避免每个请求重复加载模型与索引。"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, List

from src.agent.graph import DiagnosticAgent
from src.agent.multi_agent import SupervisorAgent
from src.core.config import get_settings
from src.tools.erp import ErpClient
from src.workorder.flywheel import FeedbackFlywheel
from src.workorder.service import WorkOrderService


class ServiceContainer:
    """懒加载 + 线程安全的服务容器。"""

    _instance: "ServiceContainer | None" = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self.settings = get_settings()
        self.agent = DiagnosticAgent()
        # 多 Agent 版与单体版共用同一诊断图，避免重复加载索引与模型
        self.multi_agent = SupervisorAgent(self.agent)
        self.erp = ErpClient(self.settings.section("erp"))
        self.workorders = WorkOrderService()
        self.flywheel = FeedbackFlywheel()
        self.latencies: List[float] = []
        self.requests = 0
        self.errors = 0
        self.start_time = time.time()

    @classmethod
    def get(cls) -> "ServiceContainer":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = ServiceContainer()
        return cls._instance

    # ------------------------------------------------------------------
    def record(self, elapsed_ms: float, error: bool = False) -> None:
        self.requests += 1
        if error:
            self.errors += 1
        else:
            self.latencies.append(elapsed_ms)

    def percentiles(self) -> Dict[str, float]:
        if not self.latencies:
            return {"p50_ms": 0.0, "p95_ms": 0.0}
        data = sorted(self.latencies)
        def pick(p: float) -> float:
            idx = min(len(data) - 1, max(0, int(len(data) * p) - 1))
            return round(data[idx], 2)
        return {"p50_ms": pick(0.50), "p95_ms": pick(0.95)}

    def stats(self) -> Dict[str, Any]:
        uptime = time.time() - self.start_time
        return {
            "requests": self.requests,
            "errors": self.errors,
            "qps_avg": round(self.requests / uptime, 2) if uptime else 0.0,
            "uptime_seconds": round(uptime, 1),
            **self.percentiles(),
            "agent": self.agent.stats(),
            "flywheel": self.flywheel.stats(),
            "retrieval": self.agent.retriever.stats(),
        }
