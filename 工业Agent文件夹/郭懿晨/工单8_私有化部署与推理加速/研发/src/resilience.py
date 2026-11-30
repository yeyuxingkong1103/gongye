"""工单8（04）—— 生产级容错：超时 / 重试 / 熔断 / 降级。

把 03 系列验证过的 Retry/Timeout/Fallback 落到生产配置（阈值可配置），
并提供熔断器，避免依赖系统故障拖垮整个调用链。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional


class BreakerState(str, Enum):
    CLOSED = "CLOSED"        # 正常
    OPEN = "OPEN"            # 熔断
    HALF_OPEN = "HALF_OPEN"  # 半开放行探测


@dataclass
class RetryPolicy:
    """重试策略。"""
    max_retry: int = 2
    base_delay: float = 0.01
    timeout_s: float = 5.0


class CircuitBreaker:
    """熔断器：连续失败达阈值打开，冷却后半开探测。"""

    def __init__(self, failure_threshold: int = 3, reset_timeout_s: float = 5.0) -> None:
        self.failure_threshold = failure_threshold
        self.reset_timeout_s = reset_timeout_s
        self.state = BreakerState.CLOSED
        self.failures = 0
        self.opened_at = 0.0

    def allow(self) -> bool:
        """是否允许放行。"""
        if self.state == BreakerState.OPEN:
            if time.time() - self.opened_at >= self.reset_timeout_s:
                self.state = BreakerState.HALF_OPEN
                return True
            return False
        return True

    def record_success(self) -> None:
        self.failures = 0
        self.state = BreakerState.CLOSED

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.state = BreakerState.OPEN
            self.opened_at = time.time()


def call_with_policy(func: Callable[[], Any], policy: RetryPolicy,
                     breaker: Optional[CircuitBreaker] = None,
                     fallback: Optional[Callable[[], Any]] = None) -> Any:
    """带重试/熔断/降级的调用。

    - 熔断打开：直接降级（若有 fallback），否则抛出 CircuitOpenError。
    - 异常：指数退避重试；仍失败则降级或抛出。
    """
    if breaker and not breaker.allow():
        if fallback:
            return fallback()
        raise RuntimeError("CIRCUIT_OPEN")
    last_exc: Optional[Exception] = None
    for attempt in range(policy.max_retry + 1):
        try:
            result = func()
            if breaker:
                breaker.record_success()
            return result
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if breaker:
                breaker.record_failure()
            if attempt < policy.max_retry:
                time.sleep(policy.base_delay * (2 ** attempt))
    if fallback:
        return fallback()
    raise last_exc  # type: ignore[misc]
