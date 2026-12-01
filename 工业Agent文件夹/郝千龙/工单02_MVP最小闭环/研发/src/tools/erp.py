# -*- coding: utf-8 -*-
"""ERP 备件库存工具（工单 03-4 任务 2）。

契约：``query_spare_inventory(part_no, site_id)``
返回：本地库存、安全库存、缺件标志、库位、跨仓库存与到货时间、数据状态。

工程红线：
1. 所有查询必须带来源与时间戳；
2. ERP 异常时返回 ``stock_status=UNKNOWN`` 并阻断自动派工，**不得假定库存充足**；
3. 本地缺件（local_stock<=0 且 is_shortage）必须生成调拨申请草稿（由工单服务完成）。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List

import httpx

# 备件主数据（Mock，标注 MOCK）：对齐《备件安全库存表》的物料口径
MOCK_CATALOG: Dict[str, Dict[str, Any]] = {
    "SP-INV-IGBT-03": {"name": "IGBT模块 FF450R12KE4", "safety_stock": 2,
                       "stock": {"East_China": 0, "South_China": 12, "Southwest_China": 3},
                       "bin": {"East_China": None, "South_China": "A-02-08", "Southwest_China": "B-01-03"},
                       "eta_days": {"South_China": 1.5, "Southwest_China": 2.5}},
    "SP-INV-FUSE-01": {"name": "快速熔断器 690V 500A", "safety_stock": 2,
                       "stock": {"East_China": 4, "South_China": 8, "Southwest_China": 2},
                       "bin": {"East_China": "A-04-12", "South_China": "A-04-12", "Southwest_China": "C-02-01"},
                       "eta_days": {"South_China": 1.5, "Southwest_China": 3.0}},
    "SP-CONTACTOR-01": {"name": "交流接触器 LC1D18M7", "safety_stock": 3,
                        "stock": {"East_China": 8, "South_China": 5, "Southwest_China": 6},
                        "bin": {"East_China": "B-01-02", "South_China": "B-01-02", "Southwest_China": "B-02-04"},
                        "eta_days": {"South_China": 1.0, "Southwest_China": 2.0}},
}


class ErpClient:
    """ERP 客户端（Mock / 真实接口双模式）。"""

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.mode = cfg.get("mode", "mock")
        self.base_url = cfg.get("base_url", "http://127.0.0.1:18888").rstrip("/")
        self.timeout = float(cfg.get("timeout_seconds", 3))
        self.max_retries = int(cfg.get("max_retries", 2))
        self.call_log: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    async def _get(self, path: str) -> Dict[str, Any]:
        last_error = None
        for attempt in range(self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.get(f"{self.base_url}{path}")
                    resp.raise_for_status()
                    data = resp.json()
                self._log(path, "OK", (time.perf_counter() - t0) * 1000)
                return data
            except Exception as exc:                    # noqa: BLE001
                last_error = exc
                self._log(path, "ERROR", (time.perf_counter() - t0) * 1000, str(exc))
                await asyncio.sleep(0.3 * (2 ** attempt))
        raise RuntimeError(f"ERP 调用失败: {last_error}")

    def _log(self, path: str, status: str, ms: float, error: str = "") -> None:
        self.call_log.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "path": path,
                              "status": status, "elapsed_ms": round(ms, 2), "error": error})

    # ------------------------------------------------------------------
    def _mock_snapshot(self, part_no: str, site_id: str) -> Dict[str, Any]:
        item = MOCK_CATALOG.get(part_no)
        if not item:
            return {"part_no": part_no, "name": None, "local_stock": None,
                    "safety_stock": None, "is_shortage": None, "bin_location": None,
                    "cross_warehouse": [], "stock_status": "UNKNOWN",
                    "stock_data_status": "MOCK", "error": "物料主数据不存在"}
        local = item["stock"].get(site_id, 0)
        safety = item["safety_stock"]
        cross = [
            {"site": s, "stock": qty, "eta_days": item["eta_days"].get(s, 9.9)}
            for s, qty in item["stock"].items() if s != site_id and qty > 0
        ]
        return {
            "part_no": part_no, "name": item["name"], "local_stock": local,
            "safety_stock": safety, "is_shortage": local <= 0,
            "bin_location": item["bin"].get(site_id),
            "cross_warehouse": sorted(cross, key=lambda x: x["eta_days"]),
            "stock_status": "OK", "stock_data_status": "MOCK",
            "queried_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "site_id": site_id,
        }

    async def query_spare_inventory(self, part_no: str, site_id: str) -> Dict[str, Any]:
        """查询单个备件库存（异步并发内部查询在批量接口中体现）。"""
        if self.mode == "mock":
            await asyncio.sleep(0.03)                    # 模拟 ERP 时延
            return self._mock_snapshot(part_no, site_id)
        try:
            data = await self._get(f"/api/erp/v1/spare/{part_no}?site={site_id}")
            data.setdefault("stock_status", "OK")
            data["stock_data_status"] = "REAL"
            data["queried_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            return data
        except Exception as exc:                        # noqa: BLE001
            # 工程红线：异常时不得假定库存充足
            return {"part_no": part_no, "name": None, "local_stock": None,
                    "safety_stock": None, "is_shortage": None, "bin_location": None,
                    "cross_warehouse": [], "stock_status": "UNKNOWN",
                    "stock_data_status": "UNAVAILABLE", "error": str(exc),
                    "queried_at": time.strftime("%Y-%m-%dT%H:%M:%S")}

    async def query_many(self, parts: List[Dict[str, Any]], site_id: str,
                         concurrency: int = 6) -> Dict[str, Any]:
        """批量并发布件查询，返回 p95 时延与缺件清单。"""
        sem = asyncio.Semaphore(concurrency)

        async def _one(part: Dict[str, Any]) -> Dict[str, Any]:
            async with sem:
                t0 = time.perf_counter()
                data = await self.query_spare_inventory(part["part_no"], site_id)
                data["quantity"] = part.get("quantity", 1)
                data["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return data

        t0 = time.perf_counter()
        rows = await asyncio.gather(*(_one(p) for p in parts))
        total_ms = (time.perf_counter() - t0) * 1000
        shortages = [r for r in rows if r.get("is_shortage")]
        unknown = [r for r in rows if r.get("stock_status") == "UNKNOWN"]
        latencies = sorted(r["elapsed_ms"] for r in rows) or [0.0]
        p95 = latencies[max(0, int(len(latencies) * 0.95) - 1)]
        return {
            "items": rows, "site_id": site_id, "shortage_count": len(shortages),
            "unknown_count": len(unknown),
            "allow_auto_dispatch": not unknown,      # 库存未知 -> 阻断自动派工
            "total_ms": round(total_ms, 2), "p95_ms": round(p95, 2),
            "concurrency": concurrency, "data_status": "MOCK" if self.mode == "mock" else "REAL",
        }

    def log_stats(self) -> Dict[str, Any]:
        return {"calls": len(self.call_log),
                "errors": sum(1 for r in self.call_log if r["status"] == "ERROR"),
                "mode": self.mode}
