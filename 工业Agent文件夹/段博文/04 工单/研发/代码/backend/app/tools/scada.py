"""
SCADA 实时数据工具（Scada-LTS）。

三种运行模式：
- live：调用 Scada-LTS REST 接口（/api/point_value/getValue/{xid}、/api/alarms/live），
        带超时、重试、熔断；生产环境由客户提供真实地址与账号。
- mock：读取 data/scada/points.json 快照，所有结果明确标记 MOCK，禁止当作真实采集。
- fault：模拟 SCADA 不可用（接口超时/熔断），用于降级演练与评测。

降级策略：SCADA 不可用时仍可使用知识库与图谱给出“待现场核验”的诊断，
但置信度下降并提示人工复核，不编造实时数值。
"""
import json
import logging
import time
from typing import Dict, List, Optional

import requests

from app import config
from app.tools.circuit_breaker import CircuitBreaker

logger = logging.getLogger(__name__)


class ScadaClient:
    """SCADA 查询客户端。"""

    def __init__(self) -> None:
        self.mode = config.SCADA_MODE
        self.breaker = CircuitBreaker("SCADA", config.BREAKER_FAIL_THRESHOLD, config.BREAKER_RESET_SECONDS)
        self.snapshot = json.loads(config.SCADA_FILE.read_text(encoding="utf-8"))
        self.session = requests.Session()

    def query(self, device_no: str, mode: Optional[str] = None) -> Dict:
        """查询设备实时测点与活跃告警。"""
        effective = (mode or self.mode).lower()
        if effective == "fault":
            return self._degraded(device_no, "模拟 SCADA 接口超时（演练用）")
        if effective == "live" and config.SCADA_MODE == "live":
            try:
                return self.breaker.call(self._live_query, device_no)
            except Exception as exc:
                return self._degraded(device_no, f"SCADA 调用失败：{exc}")
        return self._mock_query(device_no)

    def _live_query(self, device_no: str) -> Dict:
        """真实接口：逐个测点请求，统计异常与告警。"""
        device = self.snapshot.get("devices", {}).get(device_no, {})
        xids = [p["xid"] for p in device.get("points", [])]
        points = []
        for xid in xids:
            last_exc = None
            for attempt in range(config.SCADA_RETRY + 1):
                try:
                    resp = self.session.get(
                        f"{config.SCADA_BASE_URL}/api/point_value/getValue/{xid}",
                        auth=(config.SCADA_USERNAME, config.SCADA_PASSWORD),
                        timeout=config.SCADA_TIMEOUT,
                    )
                    resp.raise_for_status()
                    value = resp.json().get("value")
                    points.append({"xid": xid, "name": xid, "value": value, "quality": "GOOD"})
                    break
                except Exception as exc:
                    last_exc = exc
                    time.sleep(config.RETRY_BACKOFF * (attempt + 1))
            else:
                raise RuntimeError(f"测点 {xid} 连续失败：{last_exc}")
        return self._pack(device_no, points, self._live_alarms(), "LIVE", False, "")

    def _mock_query(self, device_no: str) -> Dict:
        """快照模式：从 JSON 读取，明确标记 MOCK。"""
        device = self.snapshot.get("devices", {}).get(device_no)
        if not device:
            return self._degraded(device_no, "该设备未配置 SCADA 测点")
        return self._pack(device_no, device.get("points", []), device.get("alarms", []),
                          "MOCK", False, "")

    def _live_alarms(self) -> List[Dict]:
        """读取 Scada-LTS 活跃告警（失败不影响主流程）。"""
        try:
            resp = self.session.get(f"{config.SCADA_BASE_URL}/api/alarms/live",
                                    auth=(config.SCADA_USERNAME, config.SCADA_PASSWORD),
                                    timeout=config.SCADA_TIMEOUT)
            resp.raise_for_status()
            return resp.json() if isinstance(resp.json(), list) else []
        except Exception:
            return []

    def _degraded(self, device_no: str, reason: str) -> Dict:
        """降级结果：不给数值，明确数据缺失。"""
        return {"device_no": device_no, "status": "DEGRADED", "source": "SCADA_UNAVAILABLE",
                "data_status": "MISSING", "points": [], "alarms": [], "anomalies": [],
                "summary": f"SCADA 数据不可用：{reason}；诊断仅依据知识库与图谱，须现场核验。",
                "degraded": True, "detail": reason}

    @staticmethod
    def _pack(device_no: str, points: List[Dict], alarms: List[Dict],
              source: str, degraded: bool, detail: str) -> Dict:
        """统一结果结构并计算越限项。"""
        anomalies = []
        for p in points:
            value, warn, trip = p.get("value"), p.get("warning_threshold"), p.get("trip_threshold")
            if value is None or warn is None:
                continue
            if trip is not None and value >= trip:
                anomalies.append({"name": p["name"], "value": value, "unit": p.get("unit", ""),
                                  "level": "TRIP", "threshold": trip})
            elif value >= warn:
                anomalies.append({"name": p["name"], "value": value, "unit": p.get("unit", ""),
                                  "level": "WARN", "threshold": warn})
        summary = "; ".join(
            f"{a['name']}={a['value']}{a['unit']}（越限 {a['level']}）" for a in anomalies
        ) or "关键测点均在阈值内"
        if alarms:
            summary += "；活跃告警：" + "、".join(f"{a.get('code')} {a.get('message', '')}" for a in alarms)
        return {"device_no": device_no, "status": "OK", "source": source,
                "data_status": source, "points": points, "alarms": alarms,
                "anomalies": anomalies, "degraded": degraded,
                "detail": detail, "summary": summary}

    @staticmethod
    def evidence_text(result: Dict) -> str:
        """把 SCADA 结果转成证据文本，参与诊断与评测。"""
        if result.get("degraded"):
            return result.get("summary", "SCADA 数据不可用")
        return f"SCADA（{result.get('data_status')}）实时数据：{result.get('summary', '')}"

    def health(self) -> Dict:
        """健康检查：供一键脚本与 /health 聚合。"""
        return {"mode": self.mode, "breaker": self.breaker.status()}
