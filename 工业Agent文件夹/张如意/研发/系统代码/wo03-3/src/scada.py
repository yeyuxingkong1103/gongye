"""SCADA 工具异常治理：超时(5s)→重试(≤2,指数退避)→降级。

复用 common.tools.scada_point/scada_alarms（全部 MOCK，禁止伪装真实现场数据）。
支持 fault 注入用于真实断言测试；并发查询多测点并记录并发度与耗时。
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor

from common.config import MOCK, SCADA_RETRY, SCADA_TIMEOUT
from common.tools import scada_alarms, scada_point

POINTS = (
    "DP_INVERTER_01_DC_VOLT",
    "DP_INVERTER_01_TEMP",
    "DP_MOTOR_TEMP",
    "DP_INVERTER_01_FREQ",
    "DP_MAIN_CURRENT_A",
)
THRESHOLD_HINT = {
    "DP_INVERTER_01_DC_VOLT": "510~580V",
    "DP_INVERTER_01_TEMP": "≤75℃",
    "DP_MOTOR_TEMP": "≤90℃",
    "DP_INVERTER_01_FREQ": "0~50Hz",
    "DP_MAIN_CURRENT_A": "≤80A",
}


def scada_query(xid: str, *, timeout: int = SCADA_TIMEOUT, retry: int = SCADA_RETRY,
                fault: str | None = None, backoff: float = 0.02,
                tracer=None) -> dict:
    """单次测点查询完整异常治理链。

    fault: None / "timeout" / "error" —— 仅用于测试与降级演示，不改变真实数据。
    """
    attempts = 0
    errors: list[str] = []
    for i in range(retry + 1):
        attempts = i + 1
        try:
            if fault == "timeout":
                raise TimeoutError(f"SCADA read timeout after {timeout}s (simulated)")
            if fault == "error":
                raise RuntimeError("SCADA gateway error (simulated)")
            # 真超时保护：future.result(timeout)；Mock 工具本身瞬时返回
            with ThreadPoolExecutor(max_workers=1) as ex:
                fut = ex.submit(scada_point, xid, timeout=timeout, retry=0)
                d = fut.result(timeout=timeout)
            if d.get("quality") != "GOOD" or d.get("value") is None:
                raise ValueError(f"invalid point quality={d.get('quality')} value={d.get('value')}")
            return {
                "xid": xid, "value": d["value"], "unit": d["unit"],
                "quality": d["quality"], "threshold": d.get("threshold", THRESHOLD_HINT.get(xid, "")),
                "timestamp": d.get("timestamp", ""), "data_status": MOCK,
                "source": d.get("source", "Scada-LTS(MOCK)"), "status": "ok",
                "attempts": attempts, "degraded": False, "evidence_level": "B",
                "errors": errors,
            }
        except Exception as e:  # noqa: BLE001
            errors.append(f"{type(e).__name__}: {e}")
            if i >= retry:
                return {
                    "xid": xid, "value": None, "unit": "", "quality": "UNAVAILABLE",
                    "threshold": THRESHOLD_HINT.get(xid, ""), "timestamp": "",
                    "data_status": MOCK, "source": "Scada-LTS(MOCK-FALLBACK)",
                    "status": "fallback", "attempts": attempts, "degraded": True,
                    "evidence_level": "D", "errors": errors,
                }
            time.sleep(min(backoff * (2 ** i), 0.2))  # 指数退避（压缩退避，报告口径注明）
    raise AssertionError("unreachable")


def query_points(xids=POINTS, *, timeout: int = SCADA_TIMEOUT, retry: int = SCADA_RETRY,
                 fault: str | None = None, fault_xid: str | None = None,
                 backoff: float = 0.02, tracer=None) -> dict:
    """并发查询多测点 + 活跃告警，返回统一 SCADA 数据块（全部 MOCK）。"""
    t0 = time.perf_counter()
    ids = list(xids)

    def one(xid):
        f = fault if (fault and (fault_xid is None or fault_xid == xid)) else None
        if tracer is not None:
            with tracer.span("scada_point", xid=xid, fault=f or "none"):
                return scada_query(xid, timeout=timeout, retry=retry, fault=f,
                                   backoff=backoff, tracer=tracer)
        return scada_query(xid, timeout=timeout, retry=retry, fault=f, backoff=backoff)

    with ThreadPoolExecutor(max_workers=min(5, max(1, len(ids)))) as ex:
        points = list(ex.map(one, ids))
    alarms = scada_alarms(acknowledged=False)
    return {
        "points": points,
        "alarms": alarms,
        "data_status": MOCK,
        "source": "Scada-LTS(MOCK)",
        "status": "ok" if not any(p["degraded"] for p in points) else "degraded",
        "degraded_count": sum(1 for p in points if p["degraded"]),
        "concurrency": min(5, max(1, len(ids))),
        "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
        "config": {"timeout_s": timeout, "retry": retry, "backoff_base_s": backoff},
        "note": "教学仿真测点，非真实现场采集；写操作未执行",
    }


def overlimit_points(points: list[dict]) -> list[dict]:
    """依据知识库阈值口径（此处用测点自带阈值）标记越限测点。"""
    out = []
    for p in points:
        if p.get("degraded") or p.get("value") is None:
            continue
        thr = p.get("threshold", "")
        v = p["value"]
        hit = False
        if "≤" in thr:
            try:
                hit = v > float(re.findall(r"[\d.]+", thr)[0])
            except (ValueError, IndexError):
                hit = False
        elif "~" in thr:
            try:
                nums = [float(x) for x in re.findall(r"[\d.]+", thr)]
                if len(nums) == 2:
                    hit = not (nums[0] <= v <= nums[1])
            except (ValueError, IndexError):
                hit = False
        if hit:
            out.append({**p, "over_limit": True})
    return out
