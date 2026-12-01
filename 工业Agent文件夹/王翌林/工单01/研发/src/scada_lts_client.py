# -*- coding: utf-8 -*-
"""
Scada-LTS REST API 客户端（工单01交付物）
================================================
用途：
    1. 验证 Scada-LTS 实时测点与活跃告警接口是否连通；
    2. 供后续 LangGraph 诊断 Agent 以工具（Tool）方式调用；
    3. 为对接契约提供可执行、可测试的参考实现。

设计约束（对齐工单要求）：
    - 面向对象：所有能力封装在 ScadaLTSClient 类中；
    - 单文件不超过 300 行；
    - 关键逻辑均加注释；
    - 默认使用 HTTP Basic Auth，也兼容 /api/login 的 Session Cookie；
    - 返回统一的数据结构，便于 Agent 侧做证据融合。

典型用法：
    client = ScadaLTSClient("http://localhost:8080/Scada-LTS")
    client.login()
    print(client.get_point_value("DP_INVERTER_01_DC_VOLT"))
    print(client.search_active_events(alarm_level="CRITICAL"))

命令行：
    python scada_lts_client.py --base-url http://localhost:8080/Scada-LTS \
        --xid DP_INVERTER_01_DC_VOLT --events
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

import requests


@dataclass
class PointValue:
    """测点实时值统一模型：屏蔽 Scada-LTS 不同版本的字段差异。"""
    xid: str
    value: Any
    unit: str = ""
    timestamp: str = ""
    quality: str = "UNKNOWN"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ScadaLTSClient:
    """Scada-LTS 轻量客户端，仅覆盖诊断 Agent 所需的三类接口。"""

    def __init__(
        self,
        base_url: str = "http://localhost:8080/Scada-LTS",
        username: str = "admin",
        password: str = "admin",
        timeout: int = 10,
        session: Optional[requests.Session] = None,
    ) -> None:
        # 去掉末尾斜杠，避免拼接出双斜杠
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        # 允许注入 Session，便于 pytest 使用假会话，不依赖真实服务
        self.session = session or requests.Session()
        self.session.auth = (username, password)
        self.session.headers.update({"Accept": "application/json"})
        self._logged_in = False

    # ------------------------------------------------------------------ 认证
    def login(self) -> bool:
        """
        建立会话。Scada-LTS 2.7.8 实际使用表单登录 /login.htm，
        成功后由 Tomcat 写入 JSESSIONID；/api/login 作为兼容兜底。
        """
        form_url = f"{self.base_url}/login.htm"
        payload = {"username": self.username, "password": self.password}
        try:
            resp = self.session.post(form_url, data=payload, timeout=self.timeout, allow_redirects=True)
            if resp.status_code in (200, 204, 302) and "login.htm" not in resp.url:
                self._logged_in = True
                return True
        except requests.RequestException:
            pass
        try:
            resp = self.session.post(f"{self.base_url}/api/login", json=payload, timeout=self.timeout)
            self._logged_in = resp.status_code in (200, 204, 302)
        except requests.RequestException:
            self._logged_in = False
        return self._logged_in

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        """统一 GET：处理状态码、JSON/纯文本两种返回体。"""
        url = f"{self.base_url}{path}"
        resp = self.session.get(url, params=params, timeout=self.timeout)
        if resp.status_code == 401:
            raise PermissionError("Scada-LTS 认证失败：请检查用户名/密码或会话是否过期")
        if resp.status_code == 404:
            raise LookupError(f"Scada-LTS 资源不存在：{path}")
        resp.raise_for_status()
        # Scada-LTS 的 getValue 可能直接返回数字/字符串，也可能返回 JSON 对象
        try:
            return resp.json()
        except ValueError:
            return resp.text.strip()

    # -------------------------------------------------------------- 实时测点
    def get_point_value(self, xid: str) -> PointValue:
        """接口1：GET /api/point_value/getValue/{xid}。"""
        data = self._get(f"/api/point_value/getValue/{xid}")
        return self._normalize_point(xid, data)

    def get_latest_values(self, xids: Iterable[str]) -> List[PointValue]:
        """
        批量获取最新值。
        工单约定接口为 GET /api/point_value/getLatestValues；
        Scada-LTS 2.7.8 未暴露该批量端点，捕获 404 后自动回退为逐点 getValue。
        """
        xid_list = [x for x in xids if x]
        if not xid_list:
            return []
        try:
            data = self._get("/api/point_value/getLatestValues", {"xids": ",".join(xid_list)})
        except LookupError:
            # 兼容策略：版本不支持批量接口时，循环单点查询，行为对上层保持一致
            return [self.get_point_value(xid) for xid in xid_list]
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return [self._normalize_point(item.get("xid", ""), item) for item in data["items"]]
        if isinstance(data, list):
            return [self._normalize_point(item.get("xid", ""), item) for item in data]
        if isinstance(data, dict):
            return [self._normalize_point(k, {"value": v}) for k, v in data.items()]
        return []

    @staticmethod
    def _normalize_point(xid: str, data: Any) -> PointValue:
        """归一化 Scada-LTS 2.7.8 实际返回体与批量接口约定返回体。"""
        if isinstance(data, dict):
            raw_value = data.get("value", data.get("pointValue"))
            enabled = bool(data.get("enabled", True))
            if data.get("quality"):
                quality = str(data["quality"]).upper()
            else:
                quality = "GOOD" if enabled and raw_value is not None else ("BAD" if not enabled else "UNCERTAIN")
            # Scada-LTS 的 ts 为毫秒时间戳；统一转 ISO8601 便于入证据链
            ts = data.get("ts", data.get("timestamp", data.get("time", "")))
            if isinstance(ts, (int, float)) and ts:
                ts = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat()
            return PointValue(
                xid=str(data.get("xid") or xid),
                value=raw_value,
                unit=str(data.get("unit", data.get("units", "")) or ""),
                timestamp=str(ts or ""),
                quality=quality,
            )
        return PointValue(xid=xid, value=data, quality="UNKNOWN" if data is not None else "BAD")

    # -------------------------------------------------------------- 活跃告警
    def search_active_events(
        self,
        acknowledged: bool = False,
        alarm_level: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        接口2：POST /api/events/search/。
        Scada-LTS 2.7.8 该接口只接受 POST + JsonEventSearch 请求体；
        查询最近 30 天、未确认事件，alarmLevel 映射为 0=全部，1=信息…4=生命安全。
        """
        level_map = {"INFO": 1, "URGENT": 2, "CRITICAL": 3, "LIFE_SAFETY": 4}
        today = datetime.now()
        payload = {
            "startDate": (today - timedelta(days=30)).strftime("%Y-%m-%d"),
            "endDate": today.strftime("%Y-%m-%d"),
            "startTime": "00:00",
            "endTime": "23:59",
            "alarmLevel": level_map.get((alarm_level or "").upper(), 0),
            "keywords": "",
            "status": "ACTIVE" if not acknowledged else "ACKNOWLEDGED",
            "eventSourceType": 0,
            "datapoint": "",
            "limit": 100,
            "offset": 0,
            "sortBy": ["eventId"],
            "sortDesc": [True],
        }
        url = f"{self.base_url}/api/events/search/"
        resp = self.session.post(url, json=payload, timeout=self.timeout)
        if resp.status_code == 401:
            raise PermissionError("Scada-LTS 认证失败：请先调用 login() 或检查会话")
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            rows = data.get("rows", data.get("items", []))
            return rows if isinstance(rows, list) else []
        return data if isinstance(data, list) else []

    # -------------------------------------------------------------- 阈值校验
    @staticmethod
    def evaluate_against_threshold(point: PointValue, low: float, high: float) -> Dict[str, Any]:
        """
        将实时值与点检阈值比对，供 Agent 拉升/降低置信度。
        返回结构可直接写入工单 evidence_sources。
        """
        try:
            numeric = float(point.value)
        except (TypeError, ValueError):
            return {"xid": point.xid, "verdict": "UNPARSABLE", "value": point.value}
        if numeric < low:
            verdict = "LOW"
        elif numeric > high:
            verdict = "HIGH"
        else:
            verdict = "NORMAL"
        return {
            "xid": point.xid,
            "value": numeric,
            "unit": point.unit,
            "range": [low, high],
            "verdict": verdict,
            "quality": point.quality,
        }

    def close(self) -> None:
        """释放连接池。"""
        self.session.close()

    def __enter__(self) -> "ScadaLTSClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _main(argv: Optional[List[str]] = None) -> int:
    """命令行验证入口：输出 JSON，便于截图/留档。"""
    parser = argparse.ArgumentParser(description="Scada-LTS 接口连通性验证")
    parser.add_argument("--base-url", default="http://localhost:8080/Scada-LTS")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="admin")
    parser.add_argument("--xid", default="DP_INVERTER_01_DC_VOLT")
    parser.add_argument("--events", action="store_true", help="同时验证活跃告警接口")
    parser.add_argument("--alarm-level", default="CRITICAL")
    args = parser.parse_args(argv)

    client = ScadaLTSClient(args.base_url, args.username, args.password)
    result: Dict[str, Any] = {"base_url": args.base_url, "login": client.login()}
    try:
        point = client.get_point_value(args.xid)
        result["point"] = point.to_dict()
        if args.events:
            result["events"] = client.search_active_events(alarm_level=args.alarm_level)
    except Exception as exc:  # noqa: BLE001 - CLI 需要把错误原样输出
        result["error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    finally:
        client.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
