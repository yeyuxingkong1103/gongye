"""工单03-3 任务2：SCADA 实时数据工具与异常治理链。

职责：封装测点查询/告警查询，实现超时 5s → 重试 ≤2（指数退避）→
      降级（历史测点或标记不可用并降低证据等级），异步并发多测点。
说明：MOCK_SCADA_SNAPSHOT 代理，绝不把示例 88℃/ERR04 伪装成真实现场采集；
      data_status 明确标注 MOCK / UNAVAILABLE / HISTORICAL。
"""
import asyncio
import time
from typing import Dict, List

from wo3_config import Wo3Config


class ScadaPoint:
    """单个测点读数（含质量位推导与数据来源标注）。"""

    def __init__(self, xid: str, value: float, unit: str,
                 ts: int, enabled: bool = True,
                 data_status: str = "MOCK") -> None:
        """初始化测点快照。"""
        self.xid = xid
        self.value = value
        self.unit = unit
        self.ts = ts
        self.enabled = enabled
        self.data_status = data_status
        self.quality = ("GOOD" if enabled and ts > 0 else "UNAVAILABLE")

    def to_dict(self) -> Dict:
        """序列化（quality 为推导值，非 API 原生字段）。"""
        return {"xid": self.xid, "value": self.value, "unit": self.unit,
                "ts": self.ts, "enabled": self.enabled,
                "quality": self.quality, "quality_flag_source": "DERIVED",
                "data_status": self.data_status}


class MockScadaClient:
    """Scada-LTS REST API 的 MOCK 客户端（含真实接口契约路径）。"""

    # 工单03-3 重点监控测点（示例值，全部标注 MOCK）
    MOCK_POINTS = {
        "DP_INVERTER_01_DC_VOLT": (540.0, "V"),
        "DP_INVERTER_01_TEMP": (88.0, "℃"),
        "DP_MOTOR_01_CURRENT_U": (42.5, "A"),
        "DP_MOTOR_01_CURRENT_V": (41.8, "A"),
        "DP_MOTOR_01_CURRENT_W": (0.0, "A"),
        "DP_INVERTER_01_FREQ": (0.0, "Hz"),
    }

    def __init__(self, fail_xids: List[str] = None) -> None:
        """初始化客户端，可指定故障测点以演示降级。"""
        self.fail_xids = set(fail_xids or [])
        self.call_log: List[Dict] = []

    async def async_get_point(self, xid: str, timeout_s: float = 5.0) -> Dict:
        """异步单测点查询（timeout → retry → fallback）。"""
        start = time.perf_counter()
        attempts = 0
        for attempts in range(1, Wo3Config.RERANK_MAX_RETRY + 1):
            try:
                await asyncio.sleep(0.01)  # HTTP I/O 代理
                if xid in self.fail_xids:
                    raise TimeoutError(f"{xid} timeout after {timeout_s}s")
                value, unit = self.MOCK_POINTS.get(xid, (None, ""))
                if value is None:
                    return {"xid": xid, "status": "UNAVAILABLE",
                            "data_status": "MOCK", "value": None,
                            "evidence_level": "DROPPED", "attempts": attempts}
                pt = ScadaPoint(xid, value, unit, int(time.time()))
                result = {**pt.to_dict(), "status": "OK",
                          "evidence_level": "NORMAL", "attempts": attempts}
                break
            except TimeoutError:
                if attempts < Wo3Config.RERANK_MAX_RETRY:
                    await asyncio.sleep(0.01 * (2 ** attempts))
                    continue
                # 降级：标记不可用并降低证据等级
                result = {"xid": xid, "status": "FALLBACK",
                          "data_status": "MOCK", "value": None,
                          "evidence_level": "DEGRADED", "attempts": attempts,
                          "fallback_reason": "TIMEOUT_RETRY_EXHAUSTED"}
        latency = (time.perf_counter() - start) * 1000
        entry = {"api": f"GET /api/point_value/getValue/{xid}",
                 "latency_ms": round(latency, 3), **result}
        self.call_log.append(entry)
        return result

    async def async_get_points(self, xids: List[str]) -> List[Dict]:
        """异步并发查询多测点（gather 等价）。"""
        return await asyncio.gather(*(self.async_get_point(x) for x in xids))

    def get_points(self, xids: List[str]) -> List[Dict]:
        """同步入口。"""
        return asyncio.run(self.async_get_points(xids))

    def get_active_alarms(self) -> List[Dict]:
        """活跃告警查询（MOCK；真实接口 POST /api/events/search）。"""
        alarms = [{"event_code": "ERR04", "device": "EQ-PORT-CRANE-03",
                   "level": "P1", "ts": int(time.time()),
                   "data_status": "MOCK",
                   "api": "POST /api/events/search"}]
        self.call_log.append({"api": "POST /api/events/search",
                              "result_count": len(alarms)})
        return alarms


class ThresholdCrossChecker:
    """现场参数 × 知识库阈值交叉校验（工单03-3任务2第8条）。"""

    THRESHOLDS = {
        "DP_INVERTER_01_TEMP": ("max", 80.0, "℃"),
        "DP_MOTOR_01_CURRENT_W": ("min", 5.0, "A"),
        "DP_INVERTER_01_DC_VOLT": ("range", (380.0, 600.0), "V"),
    }

    @classmethod
    def check(cls, points: List[Dict]) -> List[Dict]:
        """返回越限项（仅对 data_status=MOCK 的测点做演示校验）。"""
        out = []
        for pt in points:
            rule = cls.THRESHOLDS.get(pt["xid"])
            if not rule or pt.get("value") is None:
                continue
            op, threshold, unit = rule
            value = pt["value"]
            breach = (value > threshold if op == "max" else
                      value < threshold if op == "min" else
                      not (threshold[0] <= value <= threshold[1]))
            if breach:
                out.append({"xid": pt["xid"], "value": value, "unit": unit,
                            "threshold": threshold, "operator": op,
                            "data_status": pt.get("data_status", "MOCK")})
        return out
