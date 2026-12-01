"""轻量熔断器：CLOSED → OPEN（连续失败）→ HALF_OPEN（冷却后探测）→ CLOSED。"""
import threading
import time
from typing import Any, Callable, Dict


class CircuitBreaker:
    """按依赖系统维护熔断状态，避免故障扩散拖垮 Agent。"""

    def __init__(self, name: str, fail_threshold: int = 3, reset_seconds: float = 30) -> None:
        self.name = name
        self.fail_threshold = fail_threshold
        self.reset_seconds = reset_seconds
        self.failures = 0
        self.opened_at = 0.0
        self.state = "CLOSED"
        self._lock = threading.Lock()

    def allow(self) -> bool:
        """是否允许发起调用。"""
        with self._lock:
            if self.state == "CLOSED":
                return True
            if self.state == "OPEN" and time.time() - self.opened_at >= self.reset_seconds:
                self.state = "HALF_OPEN"
                return True
            return self.state == "HALF_OPEN"

    def success(self) -> None:
        """调用成功：恢复闭合。"""
        with self._lock:
            self.failures = 0
            self.state = "CLOSED"

    def failure(self) -> None:
        """调用失败：累计到阈值后打开。"""
        with self._lock:
            self.failures += 1
            if self.failures >= self.fail_threshold:
                self.state = "OPEN"
                self.opened_at = time.time()

    def call(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """受保护的调用：熔断打开时直接抛错，由上层降级。"""
        if not self.allow():
            raise RuntimeError(f"{self.name} 熔断中，拒绝调用")
        try:
            result = func(*args, **kwargs)
            self.success()
            return result
        except Exception:
            self.failure()
            raise

    def status(self) -> Dict:
        """状态快照，写入 Trace 与监控面板。"""
        return {"name": self.name, "state": self.state, "failures": self.failures,
                "reset_seconds": self.reset_seconds}
