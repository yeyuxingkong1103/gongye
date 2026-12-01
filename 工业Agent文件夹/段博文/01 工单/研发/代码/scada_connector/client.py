"""Scada-LTS REST 客户端。

设计要点：
1. requests.Session 复用 TCP 连接与 JSESSIONID Cookie；
2. 会话 25 分钟主动重登（服务端空闲 30 分钟过期，留 5 分钟余量）；
3. 收到 401 时自动重登并重试一次，避免诊断链路中途掉会话；
4. 每次调用记录耗时，供 trace 与性能优化取证；
5. 连接/超时统一抛 ScadaUnavailableError，供上层降级（置信度压到 0.74 转人工）。
"""
from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

from .config import ScadaConfig


class ScadaError(RuntimeError):
    """Scada 调用异常基类。"""


class ScadaAuthError(ScadaError):
    """登录失败或凭证被拒。"""


class ScadaUnavailableError(ScadaError):
    """服务不可达/超时，触发 Agent 降级。"""


class ScadaNotFoundError(ScadaError):
    """xid 或事件 id 不存在（404）。"""


class ScadaClient:
    """Scada-LTS 客户端：统一封装登录、点值、告警四类接口。"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        timeout: Optional[Tuple[float, float]] = None,
    ) -> None:
        self.base_url = (base_url or ScadaConfig.BASE_URL).rstrip("/")
        self.username = username or ScadaConfig.USERNAME
        self.password = password or ScadaConfig.PASSWORD
        self.timeout = timeout or ScadaConfig.TIMEOUT
        # 连接池复用：HTTPAdapter 默认 10 连接，足够单 Agent 并发
        self.session = requests.Session()
        self._login_at: float = 0.0
        self._logged_in: bool = False

    # ------------------------------------------------------------------ 会话
    def login(self) -> Dict[str, Any]:
        """登录并保存 Cookie；失败抛 ScadaAuthError。"""
        try:
            resp = self.session.post(
                f"{self.base_url}/api/login",
                json={"username": self.username, "password": self.password},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:  # 网络层异常统一转不可用
            raise ScadaUnavailableError(f"Scada 登录失败（网络不可达）：{exc}") from exc
        if resp.status_code != 200:
            raise ScadaAuthError(f"Scada 登录被拒：HTTP {resp.status_code}")
        self._login_at = time.time()
        self._logged_in = True
        return resp.json()

    def logout(self) -> None:
        """登出并清空本地会话状态。"""
        try:
            self.session.get(f"{self.base_url}/api/logout", timeout=self.timeout)
        except requests.RequestException:
            pass  # 登出失败不影响主流程
        self.session.cookies.clear()
        self._logged_in = False

    def clear_session(self) -> None:
        """仅清除本地 Cookie，用于模拟会话过期（探针专用）。"""
        self.session.cookies.clear()
        self._logged_in = False

    def ensure_session(self) -> None:
        """会话探活：未登录或距上次登录超过 25 分钟则重新登录。"""
        if not self._logged_in:
            self.login()
            return
        if time.time() - self._login_at > ScadaConfig.SESSION_REFRESH_SECONDS:
            self.login()

    # -------------------------------------------------------------- 底层请求
    def _request(self, method: str, path: str, **kwargs: Any) -> Tuple[Any, float]:
        """发送请求并返回 (json, 耗时ms)；401 自动重登一次。"""
        self.ensure_session()
        url = f"{self.base_url}{path}"
        started = time.perf_counter()
        try:
            resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise ScadaUnavailableError(f"Scada 接口不可用：{method} {path} {exc}") from exc

        # 会话被服务端回收：重登一次后重放请求
        if resp.status_code == 401:
            self.login()
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:
                raise ScadaUnavailableError(f"Scada 重试失败：{method} {path} {exc}") from exc

        latency = round((time.perf_counter() - started) * 1000, 2)
        if resp.status_code == 404:
            raise ScadaNotFoundError(f"资源不存在：{path}")
        if resp.status_code >= 400:
            raise ScadaError(f"Scada 返回异常 HTTP {resp.status_code}：{path}")
        return resp.json(), latency

    # -------------------------------------------------------------- 业务方法
    def get_value(self, xid: str) -> Dict[str, Any]:
        """单点最新值，返回统一结构（含耗时）。"""
        data, latency = self._request("GET", f"/api/point_value/getValue/{xid}")
        return {"ok": True, "xid": xid, "data": data, "latency_ms": latency}

    def get_latest_values(self, xids: Iterable[str]) -> Dict[str, Any]:
        """批量最新值：一次 RTT 取回全部测点。"""
        joined = ",".join(xids)
        data, latency = self._request(
            "GET", "/api/point_value/getLatestValues", params={"xids": joined}
        )
        # 兼容原生返回裸数组与兼容服务返回 {"values": []} 两种形态
        values: List[Dict[str, Any]] = data["values"] if isinstance(data, dict) else data
        return {"ok": True, "count": len(values), "values": values, "latency_ms": latency}

    def search_alarms(
        self,
        alarm_level: Optional[int] = None,
        status: str = "ACTIVE",
        keywords: Optional[str] = None,
        limit: int = ScadaConfig.DEFAULT_ALARM_LIMIT,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """活跃告警检索。"""
        body: Dict[str, Any] = {"status": status, "limit": limit, "offset": offset}
        if alarm_level is not None:
            body["alarmLevel"] = alarm_level
        if keywords:
            body["keywords"] = keywords
        data, latency = self._request("POST", "/api/events/search", json=body)
        return {
            "ok": True,
            "total": data.get("total", 0),
            "items": data.get("items", []),
            "latency_ms": latency,
        }

    def ack_event(self, event_id: int) -> Dict[str, Any]:
        """确认告警，返回确认后的状态。"""
        data, latency = self._request("POST", f"/api/events/ack/{event_id}")
        return {"ok": True, "data": data, "latency_ms": latency}

    def close(self) -> None:
        """释放连接池。"""
        self.session.close()
