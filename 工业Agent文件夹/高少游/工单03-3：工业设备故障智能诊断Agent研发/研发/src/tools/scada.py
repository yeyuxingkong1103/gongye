# -*- coding: utf-8 -*-
"""SCADA 工具：2s 超时、2 次重试、失败降级缓存。"""
import time
from pathlib import Path

CACHE = {"EQ-PORT-CRANE-03": {"UDC": 486.0, "TEMP": 72.0, "quality": "GOOD", "cached_at": "2026-11-27T08:31:00+08:00"}}


class ScadaTimeout(Exception):
    pass


def _mock_read(asset_id, retries=2, fail_times=0):
    for i in range(retries + 1):
        if i >= fail_times:
            return {"asset_id": asset_id, "points": {"UDC": {"value": 486, "unit": "V", "range": [0, 600],
                                                              "quality": "GOOD", "ts": "2026-11-27T08:41:00+08:00"},
                                                     "TEMP": {"value": 72, "unit": "℃", "range": [-20, 120],
                                                              "quality": "GOOD", "ts": "2026-11-27T08:41:00+08:00"}}}
        time.sleep(0.01)
    raise ScadaTimeout("scada timeout after retries")


def read_points(asset_id, timeout_s=2, retries=2, fail_times=0):
    t0 = time.perf_counter()
    try:
        data = _mock_read(asset_id, retries, fail_times)
        data["source"] = "scada"
        return [{"kind": "tool", "ref": f"{asset_id}/UDC", "content": f"母线电压 {data['points']['UDC']['value']}V",
                 "score": 0.86, "degraded": False}]
    except ScadaTimeout:
        cached = CACHE.get(asset_id, {})
        return [{"kind": "tool", "ref": f"{asset_id}/UDC", "content": f"缓存母线电压 {cached.get('UDC')}V",
                 "score": 0.55, "degraded": True, "cached_at": cached.get("cached_at")}]
