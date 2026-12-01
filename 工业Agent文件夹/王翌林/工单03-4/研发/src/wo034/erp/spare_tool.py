# -*- coding: utf-8 -*-
"""ERP 备件查询与跨仓调拨草稿工具。

对外契约（与 设计/contracts/tools/erp_query_spare_inventory.json 一致）：
    query_spare_inventory(part_no, site_id, quantity) -> dict
只读查询；缺件时仅生成 ``status=DRAFT`` 的调拨申请草稿，绝不提交正式调拨、
绝不扣减库存（需主管审批后由 ERP 侧执行）。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from ..common.config import CONFIG, site_code, site_name
from ..common.events import EventBus
from ..common.storage.layers import LayeredStore
from ..common.utils import now_iso, sha1_text, today_compact
from .client import CONTRACT_VERSION, ErpClient


class SpareInventoryTool:
    """Agent 工具：库存查询 + 缺件判定 + 调拨草稿。"""

    NAME = "erp.query_spare_inventory"

    def __init__(self, client: ErpClient, store: Optional[LayeredStore] = None,
                 events: Optional[EventBus] = None) -> None:
        self.client = client
        self.store = store
        self.events = events or (EventBus(store) if store else None)

    async def query_spare_inventory(self, part_no: str, site_id: str,
                                    quantity: int = 1,
                                    workorder_id: str = "") -> Dict:
        raw = await self.client.query_part(part_no, site_id)
        quantity = max(1, int(quantity or 1))
        result = self._decide(raw, quantity)
        result["requested_quantity"] = quantity
        result["site_name"] = site_name(site_id)
        result["site_code"] = site_code(site_id)
        result["contract_version"] = CONTRACT_VERSION
        result["timestamp"] = now_iso()
        if self.store is not None:
            self.store.mongo.insert("erp_inventory_logs", {
                "workorder_id": workorder_id, "part_no": part_no,
                "site_id": result.get("site_name"), "site_code": result["site_code"],
                "quantity": quantity, "response": result,
                "source": result.get("source"), "contract_version": CONTRACT_VERSION,
                "created_at": result["timestamp"]})
            if result.get("stock_data_status") == "UNKNOWN" and self.events:
                self.events.emit("erp.inventory_unknown", workorder_id,
                                 {"part_no": part_no, "errors": result.get("errors", [])})
        return result

    @staticmethod
    def _decide(raw: Dict, quantity: int) -> Dict:
        data = dict(raw)
        status = data.get("stock_data_status")
        if status == "UNKNOWN":
            data.update({"is_shortage": None, "stock_status": "UNKNOWN",
                         "allow_dispatch": False,
                         "block_reason": "库存状态未知（ERP 异常），禁止自动派工"})
            return data
        if not data.get("found"):
            data.update({"is_shortage": True, "stock_status": "NOT_FOUND",
                         "allow_dispatch": False,
                         "block_reason": f"ERP 无此物料 {data.get('part_no')}"})
            return data
        local = int(data.get("local_stock") or 0)
        safety = int(data.get("safety_stock") or 0)
        shortage = local < quantity
        data.update({
            "is_shortage": shortage,
            "below_safety_stock": local < safety,
            "stock_status": "SHORTAGE" if shortage else "INSTOCK",
            "allow_dispatch": not shortage,
            "shortage_quantity": max(0, quantity - local),
        })
        if shortage:
            data["block_reason"] = (f"本地库存 {local} < 需求 {quantity}，"
                                    f"需跨仓调拨或等待到货")
        return data

    async def query_for_workorder(self, workorder: Dict,
                                  actor_id: str = "system") -> Dict:
        """按工单备件清单批量查询，并生成缺件调拨草稿。"""
        site = workorder.get("site_id") or ""
        spares_data = (workorder.get("payload") or workorder).get("required_spares") or []
        tasks = [self.query_spare_inventory(
            spare["part_no"], site, int(spare.get("quantity", 1) or 1),
            workorder.get("workorder_id", "")) for spare in spares_data]
        import asyncio

        results = list(await asyncio.gather(*tasks)) if tasks else []
        drafts: List[Dict] = []
        for result in results:
            if result.get("is_shortage") is True:
                draft = self.create_transfer_draft(
                    result, workorder.get("workorder_id", ""), actor_id)
                if draft:
                    drafts.append(draft)
        blocked = any(r.get("stock_data_status") == "UNKNOWN" for r in results) or \
            any(r.get("is_shortage") is True for r in results)
        if drafts and self.events:
            for draft in drafts:
                self.events.emit("erp.transfer_draft_created",
                                 workorder.get("workorder_id", ""), draft)
        return {"results": results, "transfer_drafts": drafts,
                "dispatch_blocked": blocked,
                "unknown_parts": [r["part_no"] for r in results
                                  if r.get("stock_data_status") == "UNKNOWN"],
                "shortage_parts": [r["part_no"] for r in results
                                   if r.get("is_shortage") is True],
                "contract_version": CONTRACT_VERSION,
                "checked_at": now_iso()}

    @staticmethod
    def create_transfer_draft(result: Dict, workorder_id: str,
                              requested_by: str = "system") -> Optional[Dict]:
        """跨仓调拨申请草稿（DRAFT，不提交、不扣库存）。"""
        candidates = [c for c in (result.get("cross_warehouse") or [])
                      if int(c.get("stock", 0)) >= int(result.get("requested_quantity", 1))]
        if not candidates:
            return None
        best = sorted(candidates, key=lambda c: (c.get("eta_days", 99), -c.get("stock", 0)))[0]
        draft_id = f"TR-{today_compact()}-{sha1_text(workorder_id + result['part_no'])[:6].upper()}"
        return {
            "draft_id": draft_id,
            "workorder_id": workorder_id,
            "part_no": result["part_no"],
            "part_name": result.get("name"),
            "quantity": result.get("requested_quantity", 1),
            "from_site": site_name(best.get("site", "")),
            "from_site_code": best.get("site"),
            "to_site": result.get("site_name"),
            "eta_days": best.get("eta_days"),
            "status": "DRAFT",
            "submitted": False,
            "requires_approval": True,
            "requested_by": requested_by,
            "source": "ERP-MOCK",
            "stock_data_status": result.get("stock_data_status", "MOCK"),
            "created_at": now_iso(),
            "note": "仅草稿：未经维修主管审批不得提交正式调拨或扣减库存",
        }

    def stats(self) -> Dict:
        return {"tool": self.NAME, "contract_version": CONTRACT_VERSION,
                "timeout_s": CONFIG.ERP_TIMEOUT_S, "retries": CONFIG.ERP_RETRIES,
                "cache_ttl_s": CONFIG.ERP_CACHE_TTL_S,
                "metrics": self.client.metrics.snapshot()}


def run_sync(coro):
    """脚本/测试中的同步入口。"""
    import asyncio

    return asyncio.run(coro)
