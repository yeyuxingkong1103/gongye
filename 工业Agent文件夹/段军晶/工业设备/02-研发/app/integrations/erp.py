# -*- coding: utf-8 -*-
"""
ERP 备件库存与跨仓调拨工具（对应工单 03-4 任务 2）
----------------------------------------------------
- 物料清单对齐《备件安全库存表.md》，并按工单契约补充 IGBT/熔断器等演示物料（data_status=MOCK）。
- 异步并发查询本地库存、安全库存、库位、跨仓库存与 ETA；记录 p95 时延。
- 异常治理：超时/重试 → Fallback 返回"库存状态未知"，阻断自动派工（不得假定库存充足）。
- 红线：只生成调拨申请草稿，未经授权不执行库存扣减或正式调拨。
"""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import HybridCache, JsonLite
from app.knowledge.knowledge_base import KnowledgeBase

SITES = ("East_China", "South_China", "Southwest_China")
SITE_NAMES = {"East_China": "华东基地", "South_China": "华南基地", "Southwest_China": "西南基地"}


@dataclass
class InventoryItem:
    """ERP 返回的备件库存结构（严格对齐工单 01 的契约字段）。"""

    part_no: str
    name: str
    model: str
    site_id: str
    local_stock: int
    safety_stock: int
    bin_location: Optional[str]
    cross_warehouse: List[Dict[str, Any]]
    data_status: str = "MOCK"
    queried_at: str = ""
    source: str = "ERP Mock API"

    @property
    def is_shortage(self) -> bool:
        return self.local_stock <= 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "part_no": self.part_no, "name": self.name, "model": self.model,
            "site_id": self.site_id, "local_stock": self.local_stock,
            "safety_stock": self.safety_stock, "is_shortage": self.is_shortage,
            "bin_location": self.bin_location, "cross_warehouse": self.cross_warehouse,
            "stock_data_status": self.data_status, "queried_at": self.queried_at,
            "source": self.source,
        }


class ErpClient:
    """ERP 客户端：本地库存 + 跨仓调拨查询，异步并发与缓存。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.cache = HybridCache("erp")
        self.kb = KnowledgeBase.get()
        self.catalog = self._build_catalog()
        self.latencies: List[float] = []

    def _build_catalog(self) -> Dict[str, Dict[str, Any]]:
        """由知识库备件表生成 ERP 物料主数据，并补充 IGBT/熔断器演示物料。"""
        try:
            self.kb.ensure_ready()
        except Exception:
            pass
        catalog: Dict[str, Dict[str, Any]] = {}
        for part in self.kb.spares:
            catalog[part["part_no"]] = {
                "name": part["name"], "model": part["model"],
                "safety_stock": int(part.get("safety_stock", 1)),
                "stock": int(part.get("stock", 0)),
                "data_status": "KNOWLEDGE+MOCK",
            }
        catalog.setdefault("SP-INV-IGBT-03", {
            "name": "IGBT模块 FF450R12KE4", "model": "FF450R12KE4",
            "safety_stock": 2, "stock": 0, "data_status": "MOCK",
        })
        catalog.setdefault("SP-INV-FUSE-01", {
            "name": "快速熔断器 690V 500A", "model": "690V/500A",
            "safety_stock": 2, "stock": 4, "data_status": "MOCK",
        })
        catalog.setdefault("SP-CONT-LC1D18M7AC220V", {
            "name": "交流接触器 LC1D18M7", "model": "LC1D18M7",
            "safety_stock": 3, "stock": 8, "data_status": "MOCK",
        })
        return catalog

    async def query_spare_inventory(self, part_no: str, site_id: str = "East_China",
                                    use_cache: bool = True) -> Dict[str, Any]:
        """查询指定基地的备件库存及跨仓库存（异步并发 + p95 统计 + 异常降级）。"""
        started = time.perf_counter()
        cache_key = f"inv:{part_no}:{site_id}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                cached["cache_hit"] = True
                return cached
        part = self.catalog.get(part_no)
        if not part:
            return {"part_no": part_no, "site_id": site_id, "error": "PART_NOT_FOUND",
                    "stock_data_status": "UNKNOWN", "is_shortage": None,
                    "message": "物料编码不在 ERP 主数据中，禁止假定库存充足"}
        try:
            local_task = asyncio.to_thread(self._local_stock, part_no, part, site_id)
            cross_task = asyncio.to_thread(self._cross_stock, part_no, part, site_id)
            local, cross = await asyncio.wait_for(
                asyncio.gather(local_task, cross_task), timeout=self.settings.erp_timeout)
            item = InventoryItem(
                part_no=part_no, name=part["name"], model=part["model"], site_id=site_id,
                local_stock=local["stock"], safety_stock=part["safety_stock"],
                bin_location=local["bin"], cross_warehouse=cross,
                data_status=part["data_status"], queried_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            result = item.to_dict()
            result["cache_hit"] = False
            JsonLite.append_jsonl(self.settings.runtime_dir / "logs" / "erp_calls.jsonl", result)
            if use_cache:
                self.cache.set(cache_key, result, ttl=300)
            self.latencies.append((time.perf_counter() - started) * 1000)
            return result
        except Exception as exc:  # noqa: BLE001 - ERP 异常必须阻断自动派工
            return {
                "part_no": part_no, "site_id": site_id, "local_stock": None,
                "safety_stock": part.get("safety_stock"), "is_shortage": None,
                "bin_location": None, "cross_warehouse": [],
                "stock_data_status": "UNKNOWN", "error": type(exc).__name__,
                "message": "ERP 接口异常，库存状态未知，已阻断自动派工（禁止假定库存充足）",
                "queried_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

    def _local_stock(self, part_no: str, part: Dict[str, Any], site_id: str) -> Dict[str, Any]:
        # 按基地生成稳定差异：华东缺 IGBT、华南有 12 件，用于演示跨仓调拨
        seed = f"{part_no}-{site_id}-{part['stock']}"
        rng = random.Random(seed)
        if part_no == "SP-INV-IGBT-03":
            stock = {"East_China": 0, "South_China": 12, "Southwest_China": 4}[site_id]
        else:
            stock = max(0, part["stock"] + rng.randint(-1, 2))
        bin_location = f"A-{rng.randint(1, 9):02d}-{rng.randint(1, 20):02d}" if stock > 0 else None
        return {"stock": stock, "bin": bin_location}

    def _cross_stock(self, part_no: str, part: Dict[str, Any], site_id: str) -> List[Dict[str, Any]]:
        rows = []
        for other in SITES:
            if other == site_id:
                continue
            local = self._local_stock(part_no, part, other)
            if local["stock"] > 0:
                rows.append({
                    "site": other, "site_name": SITE_NAMES.get(other),
                    "stock": local["stock"],
                    "eta_days": {"South_China": 1.5, "Southwest_China": 2.5,
                                 "East_China": 1.0}[other],
                })
        return sorted(rows, key=lambda r: r["eta_days"])

    async def query_many(self, requirements: List[Dict[str, Any]], site_id: str) -> Dict[str, Any]:
        """并发查询一组备件需求（诊断结果中的 required_spares）。"""
        started = time.perf_counter()
        tasks = [self.query_spare_inventory(req["part_no"], site_id) for req in requirements]
        results = await asyncio.gather(*tasks) if tasks else []
        elapsed = (time.perf_counter() - started) * 1000
        shortage, unknown, transfer_drafts, blocked_items = [], [], [], []
        for req, res in zip(requirements, results):
            if res.get("stock_data_status") == "UNKNOWN":
                unknown.append(res)
                blocked_items.append(res)
                continue
            if res.get("is_shortage"):
                shortage.append({**res, "required_qty": req.get("quantity", 1)})
                draft = self.build_transfer_draft(res, req.get("quantity", 1), site_id)
                transfer_drafts.append(draft)
                # 缺件但跨仓有货：允许带预警派工；跨仓也无货：阻断自动派工
                if not res.get("cross_warehouse"):
                    blocked_items.append(res)
        self.latencies.append(elapsed)
        return {
            "site_id": site_id, "items": results, "shortage": shortage,
            "unknown": unknown, "transfer_drafts": transfer_drafts,
            "auto_dispatch_blocked": bool(blocked_items),
            "blocking_reason": ("库存状态未知" if unknown else
                                ("本地与跨仓均无可用库存" if blocked_items else None)),
            "elapsed_ms": round(elapsed, 1),
            "p95_ms": self._p95(), "data_status": "MOCK",
        }

    @staticmethod
    def build_transfer_draft(item: Dict[str, Any], quantity: int, site_id: str) -> Dict[str, Any]:
        """生成跨仓调拨申请草稿：仅草稿，须主管审批后才能执行（工程红线）。"""
        source = (item.get("cross_warehouse") or [{}])[0]
        return {
            "draft_id": f"TRF-{time.strftime('%Y%m%d%H%M%S')}-{item['part_no'][-4:]}",
            "part_no": item["part_no"], "part_name": item["name"],
            "quantity": max(quantity, 1), "from_site": source.get("site"),
            "from_site_name": source.get("site_name"), "to_site": site_id,
            "eta_days": source.get("eta_days"), "status": "DRAFT_PENDING_APPROVAL",
            "requires_approval": True, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": "未经维修主管授权，不得执行正式调拨或库存扣减",
        }

    def _p95(self) -> float:
        if not self.latencies:
            return 0.0
        values = sorted(self.latencies)
        return round(values[int(len(values) * 0.95) - 1], 1)

    def health(self) -> Dict[str, Any]:
        return {"mode": self.settings.erp_mode, "catalog_size": len(self.catalog),
                "p95_ms": self._p95(), "cache": self.cache.snapshot(),
                "data_status": "MOCK", "sites": list(SITES)}
