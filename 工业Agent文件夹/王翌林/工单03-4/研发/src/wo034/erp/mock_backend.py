# -*- coding: utf-8 -*-
"""ERP 备件库存 Mock 后端（对齐工单01 ERP 契约）。

支持故障注入，用于验收「超时 + 重试 + Fallback」：
- none     正常返回
- timeout  每次请求都超时
- down     上游 500
- flaky    前 N 次失败，之后恢复（验证重试）
"""
from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Dict, Optional

from ..common.config import CONFIG, site_code
from ..common.errors import UpstreamError
from ..common.utils import json_read, now_iso

ASPECTS = ("local", "safety", "bin", "cross", "eta")


class ErpTimeoutError(UpstreamError):
    """ERP 备件库存 Mock 后端（对齐工单01 ERP 契约）；集中维护该职责的数据与行为。"""
    code = "TIMEOUT"
    http_status = 504


class ErpMockBackend:
    """以异步方式模拟 ERP 5 个库存维度查询。"""

    def __init__(self, data_path: Optional[Path] = None, latency_ms: Optional[int] = None,
                 error_mode: str = "none", fail_times: int = 0) -> None:
        data = json_read(data_path or CONFIG.SPARE_MOCK, default={}) or {}
        self.meta = data.get("meta", {})
        self.items = {item["part_no"]: item for item in data.get("items", [])}
        self.latency_ms = CONFIG.ERP_MOCK_LATENCY_MS if latency_ms is None else latency_ms
        self.error_mode = error_mode or "none"
        self.fail_times = fail_times
        self.attempts = 0

    def has_part(self, part_no: str) -> bool:
        return part_no in self.items

    def _maybe_fail(self) -> None:
        self.attempts += 1
        if self.error_mode == "timeout":
            raise ErpTimeoutError("ERP 库存接口超时（Mock 注入）")
        if self.error_mode == "down":
            raise UpstreamError("ERP 上游 500（Mock 注入）")
        if self.error_mode == "flaky" and self.attempts <= self.fail_times:
            raise UpstreamError(f"ERP 抖动（第 {self.attempts} 次，Mock 注入）")

    async def query_aspect(self, part_no: str, site: str, aspect: str) -> Dict:
        """单个维度查询：独立超时/重试在客户端完成。"""
        sleep_ms = self.latency_ms + random.uniform(0, self.latency_ms * 0.3)
        await asyncio.sleep(sleep_ms / 1000.0)
        self._maybe_fail()
        item = self.items.get(part_no)
        if not item:
            return {"aspect": aspect, "found": False, "part_no": part_no}
        code = site_code(site)
        warehouse = (item.get("warehouses") or {}).get(code)
        if warehouse is None:
            warehouse = (item.get("warehouses") or {}).get("East_China", {})
        cross = [dict(c) for c in item.get("cross_warehouse", [])
                 if c.get("site") != code and int(c.get("stock", 0)) > 0]
        payload = {
            "aspect": aspect, "found": True, "part_no": part_no,
            "name": item.get("name"), "model": item.get("model"),
            "unit": item.get("unit"), "abc_class": item.get("abc_class"),
            "safety_stock": int(item.get("safety_stock", 0)),
            "local_stock": int(warehouse.get("local_stock", 0)),
            "bin_location": warehouse.get("bin_location"),
            "cross_warehouse": cross,
            "eta_days": min([c.get("eta_days", 0) for c in cross], default=None),
            "site_code": code,
            "fetched_at": now_iso(),
        }
        return payload
