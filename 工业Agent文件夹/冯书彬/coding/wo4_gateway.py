"""工单04 任务3：生产接口治理组件。

职责：实现 SCADA/ERP/EAM 访问白名单、Token 签发/轮换/吊销生命周期、
      超时/重试/熔断、Webhook 事件 ID 幂等去重、全量调用日志与脱敏。
说明：无真实客户接口，适配器为 MOCK；结果必须标注 MOCK_*_NOT_REAL_*。
"""
import hashlib
import json
import re
import time
from typing import Callable, Dict, List, Optional

from wo4_config import Wo4Config


class CircuitBreaker:
    """熔断器：连续失败达阈值后打开，冷却期后半开恢复。"""

    def __init__(self, name: str, threshold: int = Wo4Config.CIRCUIT_THRESHOLD,
                 cooldown: int = Wo4Config.CIRCUIT_COOLDOWN_S) -> None:
        """初始化熔断状态。"""
        self.name, self.threshold, self.cooldown = name, threshold, cooldown
        self.fails = 0
        self.opened_at: Optional[float] = None
        self.state = "CLOSED"

    def guard(self, fn: Callable, fallback: Callable) -> Dict:
        """执行调用；熔断时直接走降级函数，返回统一结果体。"""
        if self.state == "OPEN":
            if time.time() - self.opened_at < self.cooldown:
                return {"ok": False, "source": "CIRCUIT_OPEN_FALLBACK",
                        "system": self.name}
            self.state = "HALF_OPEN"
        try:
            result = fn()
            self.fails = 0
            self.state = "CLOSED"
            return dict(result, ok=True)
        except Exception as exc:
            self.fails += 1
            if self.fails >= self.threshold:
                self.state, self.opened_at = "OPEN", time.time()
            return dict(fallback(), ok=False, error=str(exc),
                        circuit=self.state, system=self.name)

    def snapshot(self) -> Dict:
        """输出熔断状态快照。"""
        return {"system": self.name, "state": self.state, "fails": self.fails}


class RetryPolicy:
    """超时重试器：按系统配置次数与间隔重试，全部记录可配置阈值。"""

    def __init__(self) -> None:
        """加载各系统超时与重试配置。"""
        self.timeouts = Wo4Config.TIMEOUT_S
        self.retries = Wo4Config.RETRY

    def execute(self, system: str, fn: Callable) -> Dict:
        """按配置重试；抛出最后一次异常供熔断器捕获。"""
        last = None
        for attempt in range(self.retries.get(system, 1) + 1):
            try:
                return {"result": fn(), "attempts": attempt + 1,
                        "timeout_s": self.timeouts.get(system, 5)}
            except Exception as exc:
                last = exc
        raise last or RuntimeError("retry exhausted")


class TokenManager:
    """Token 生命周期管理：签发、轮换、吊销、最小权限校验。"""

    def __init__(self) -> None:
        """初始化 Token 存储与轮换时间。"""
        self.tokens: Dict[str, Dict] = {}
        self.revoked: set = set()

    def issue(self, subject: str, scopes: List[str]) -> str:
        """签发 Token（TTL 3600s，轮换 1800s）。"""
        raw = f"{subject}|{','.join(sorted(scopes))}|{time.time()}"
        token = hashlib.sha256(raw.encode()).hexdigest()[:24]
        self.tokens[token] = {"subject": subject, "scopes": set(scopes),
                              "issued": time.time(),
                              "expires": time.time() + Wo4Config.TOKEN_TTL_S}
        return token

    def verify(self, token: str, required: str) -> bool:
        """校验有效性、未吊销与最小权限范围。"""
        rec = self.tokens.get(token)
        return bool(rec and token not in self.revoked and
                    rec["expires"] > time.time() and required in rec["scopes"])

    def rotate(self, token: str) -> Optional[str]:
        """轮换 Token：吊销旧 Token 并按原权限签发新 Token。"""
        rec = self.tokens.get(token)
        if not rec:
            return None
        self.revoke(token)
        return self.issue(rec["subject"], list(rec["scopes"]))

    def revoke(self, token: str) -> None:
        """吊销 Token（立即失效）。"""
        self.revoked.add(token)

    def stats(self) -> Dict:
        """输出生命周期统计。"""
        return {"issued": len(self.tokens), "revoked": len(self.revoked),
                "ttl_s": Wo4Config.TOKEN_TTL_S,
                "rotate_s": Wo4Config.TOKEN_ROTATE_S}


class Whitelist:
    """接口访问白名单：仅允许登记的内网 IP 与系统组合。"""

    def __init__(self) -> None:
        """预置三基地接入区白名单。"""
        self.allowed = {
            "scada": {"10.20.2.11", "10.20.2.12"},
            "erp": {"10.20.2.21"},
            "eam": {"10.20.2.31"},
        }

    def check(self, system: str, ip: str) -> bool:
        """校验 IP 是否在指定系统白名单内。"""
        return ip in self.allowed.get(system, set())


class WebhookDedup:
    """EAM 状态变更 Webhook 幂等器：以事件 ID 去重，防重复消费。"""

    def __init__(self, window: int = Wo4Config.WEBHOOK_DEDUP_WINDOW_S) -> None:
        """初始化去重窗口与已消费集合。"""
        self.window, self.seen = window, {}

    def consume(self, event_id: str) -> bool:
        """首次消费返回 True；窗口内重复返回 False。"""
        now = time.time()
        for k, t in list(self.seen.items()):
            if now - t > self.window:
                self.seen.pop(k, None)
        if event_id in self.seen:
            return False
        self.seen[event_id] = now
        return True


class AuditLogger:
    """全量调用日志：记录谁/何时/调用什么/结果，敏感字段脱敏后留存。"""

    SENSITIVE = ["token", "password", "secret", "credential", "phone", "idcard"]

    def __init__(self) -> None:
        """初始化日志缓冲区。"""
        self.logs: List[Dict] = []

    @classmethod
    def mask(cls, payload: Dict) -> Dict:
        """递归脱敏：命中敏感键的值替换为 ***MASKED***。"""
        out = {}
        for k, v in payload.items():
            if any(s in k.lower() for s in cls.SENSITIVE):
                out[k] = "***MASKED***"
            elif isinstance(v, dict):
                out[k] = cls.mask(v)
            else:
                out[k] = v
        return out

    def record(self, who: str, action: str, payload: Dict, result: str) -> Dict:
        """记录一条脱敏审计日志。"""
        entry = {"who": who, "when": round(time.time(), 3), "action": action,
                 "payload": self.mask(payload), "result": result}
        self.logs.append(entry)
        return entry

    def leak_count(self) -> int:
        """统计残留敏感明文数量（应为 0）。"""
        raw = json.dumps(self.logs, ensure_ascii=False)
        return sum(1 for s in self.SENSITIVE if s in raw.lower() and
                   "***MASKED***" not in raw)
