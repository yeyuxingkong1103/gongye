#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务2 —— ERP 备件库存查询与跨仓调拨 Agent 工具。
实现 query_spare_inventory(part_no, site_id) 的 async 并发、p95 记录、
超时重试 + Fallback「库存未知」阻断派工，以及写操作授权门禁。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable

from config import CACHE_TTL_INVENTORY, MOCK_ETA_DAYS, MOCK_INVENTORY
from mock_storage import InMemoryMongoDB, InMemoryRedis, PerfRecord, PerformanceMonitor

TIMEOUT_PART_NO = "SP-TIMEOUT-001"  # 专用于超时场景的 Mock 编码，不进入库存表


class ERPInventoryTool:
    """ERP 备件工具：只读查询自主执行；扣减/调拨提交必须有主管审批。"""

    def __init__(self, mongodb: InMemoryMongoDB | None = None,
                 redis: InMemoryRedis | None = None,
                 monitor: PerformanceMonitor | None = None,
                 timeout: float = 0.15, max_retry: int = 2) -> None:
        """可注入存储与性能监视器；timeout 单位为秒。"""
        self.mongodb = mongodb or InMemoryMongoDB()
        self.redis = redis or InMemoryRedis()
        self.monitor = monitor or PerformanceMonitor()
        self.timeout = timeout
        self.max_retry = max_retry

    async def query_spare_inventory(self, part_no: str, site_id: str) -> dict[str, Any]:
        """
        查询指定基地备件库存及跨仓可用量（扫描件建议工具签名）。
        :param part_no: 备件物料编码
        :param site_id: 基地编码
        :return: 含 local_stock/safety_stock/is_shortage/bin_location/cross_warehouse/stock_data_status
        """
        start = time.perf_counter()
        cache_key = f"inv:{part_no}:{site_id}"
        cached = self.redis.get(cache_key)
        if cached:
            result = json.loads(cached)
            result["from_cache"] = True
            return result

        try:
            # 四类查询以 asyncio.gather 并发执行，压缩工单生成时延
            results = await asyncio.gather(
                self._with_retry(self._fetch_local, part_no, site_id),
                self._with_retry(self._fetch_safety, part_no, site_id),
                self._with_retry(self._fetch_cross, part_no, site_id),
                self._with_retry(self._fetch_name, part_no),
                return_exceptions=True,
            )
            if any(isinstance(r, BaseException) for r in results):
                raise results[next(i for i, r in enumerate(results)
                                   if isinstance(r, BaseException))]
            local, bin_location = results[0]
            safety, cross, name = results[1], results[2], results[3]
        except asyncio.TimeoutError:
            return self._fallback_unknown(part_no, site_id, "ERR_ERP_TIMEOUT")
        except KeyError:
            return self._fallback_unknown(part_no, site_id, "ERR_PART_NOT_FOUND")

        is_shortage = local <= 0 or local < safety
        if local > 0 and local >= safety:
            action = "USE_LOCAL"
        elif cross:
            action = "CREATE_TRANSFER_DRAFT"
        else:
            action = "ESCALATE_SEVERE_SHORTAGE"

        result = {
            "part_no": part_no, "name": name, "local_stock": local,
            "safety_stock": safety, "is_shortage": is_shortage,
            "bin_location": bin_location, "cross_warehouse": cross,
            "stock_data_status": "MOCK", "source": "ERP_MOCK",
            "queried_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "action": action, "from_cache": False,
            "concurrency": 4,
            "p95_ms": self.monitor.percentile("erp_query", 0.95),
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 2),
        }
        # 结果写 MongoDB 保留来源与时间戳；热数据写 Redis 并设 TTL
        self.mongodb.insert("inventory_snapshots", {"query": {"part_no": part_no, "site_id": site_id},
                                                    "result": result})
        self.redis.set(cache_key, json.dumps(result, ensure_ascii=False), CACHE_TTL_INVENTORY)
        self.monitor.records.append(PerfRecord("erp_query", result["elapsed_ms"]))
        return result

    async def _with_retry(self, func: Callable[..., Any], *args: Any) -> Any:
        """超时 + 有限重试（指数退避），超限则抛出 TimeoutError。"""
        for attempt in range(self.max_retry + 1):
            try:
                return await asyncio.wait_for(func(*args), timeout=self.timeout)
            except asyncio.TimeoutError:
                if attempt == self.max_retry:
                    raise
                await asyncio.sleep(0.01 * (2 ** attempt))

    async def _fetch_local(self, part_no: str, site_id: str) -> tuple[int, Any]:
        """查询本地库存与库位；超时编码用于演示 Fallback。"""
        if part_no == TIMEOUT_PART_NO:
            await asyncio.sleep(2.0)
        await asyncio.sleep(0.004)
        site = MOCK_INVENTORY[part_no]["sites"].get(site_id, {})
        return site.get("local_stock", 0), site.get("bin_location")

    async def _fetch_safety(self, part_no: str, site_id: str) -> int:
        """查询安全库存下限。"""
        await asyncio.sleep(0.003)
        return MOCK_INVENTORY[part_no]["sites"].get(site_id, {}).get("safety_stock", 0)

    async def _fetch_cross(self, part_no: str, site_id: str) -> list[dict[str, Any]]:
        """查询其他基地库存与预计到货时间。"""
        await asyncio.sleep(0.006)
        out = []
        for site, info in MOCK_INVENTORY[part_no]["sites"].items():
            if site != site_id and info["local_stock"] > 0:
                out.append({"site": site, "stock": info["local_stock"],
                            "eta_days": MOCK_ETA_DAYS.get((part_no, site), 2.0)})
        return out

    async def _fetch_name(self, part_no: str) -> str:
        """查询备件名称。"""
        await asyncio.sleep(0.002)
        return str(MOCK_INVENTORY[part_no]["name"])

    def _fallback_unknown(self, part_no: str, site_id: str, code: str) -> dict[str, Any]:
        """Fallback：库存状态未知并阻断派工，绝不虚构库存充足。"""
        result = {
            "part_no": part_no, "site_id": site_id, "local_stock": None,
            "safety_stock": None, "is_shortage": None, "bin_location": None,
            "cross_warehouse": [], "stock_data_status": "UNKNOWN",
            "source": "ERP_FALLBACK", "code": code,
            "action": "BLOCK_DISPATCH_UNKNOWN", "from_cache": False,
        }
        self.mongodb.insert("inventory_snapshots", {"query": {"part_no": part_no, "site_id": site_id},
                                                    "result": result})
        return result

    def create_transfer_draft(self, part_no: str, from_site: str, to_site: str,
                              quantity: int, requested_by: str) -> dict[str, Any]:
        """生成跨仓调拨申请草稿（只读草稿，不提交、不扣减库存）。"""
        draft = {"draft_id": f"TR-{int(time.time()*1000)}", "part_no": part_no,
                 "from_site": from_site, "to_site": to_site, "quantity": quantity,
                 "requested_by": requested_by, "status": "DRAFT_NOT_SUBMITTED",
                 "stock_data_status": "MOCK"}
        self.mongodb.insert("transfer_drafts", draft)
        return {"ok": True, "code": "OK", "draft": draft,
                "message": "草稿已生成；正式调拨须主管审批"}

    def submit_transfer(self, draft_id: str, approved_by: str | None) -> dict[str, Any]:
        """正式提交跨仓调拨：无主管审批时一律 403。"""
        if not approved_by:
            return {"ok": False, "code": "ERR_APPROVAL_REQUIRED", "draft_id": draft_id,
                    "message": "未经主管授权不得提交正式跨仓调拨"}
        self.mongodb.insert("transfer_audit", {"draft_id": draft_id, "approved_by": approved_by,
                                               "status": "SUBMITTED"})
        return {"ok": True, "code": "OK", "draft_id": draft_id, "status": "SUBMITTED"}

    def deduct_stock(self, part_no: str, site_id: str, quantity: int,
                     approved_by: str | None) -> dict[str, Any]:
        """扣减库存：无主管审批时一律 403（工程红线）。"""
        if not approved_by:
            return {"ok": False, "code": "ERR_APPROVAL_REQUIRED",
                    "message": "未经主管授权不得扣减库存"}
        self.mongodb.insert("stock_deduction_audit", {
            "part_no": part_no, "site_id": site_id, "quantity": quantity,
            "approved_by": approved_by, "status": "MOCK_DEDUCTED"})
        return {"ok": True, "code": "OK", "status": "MOCK_DEDUCTED"}
