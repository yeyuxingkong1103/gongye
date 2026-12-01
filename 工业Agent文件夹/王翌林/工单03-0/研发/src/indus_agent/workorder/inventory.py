# -*- coding: utf-8 -*-
"""任务2：ERP 备件库存查询与跨仓调拨草稿。

红线：ERP 异常时返回"库存未知"并阻断自动派工，绝不假定库存充足；
未经授权不得扣减库存或提交正式调拨，只生成 DRAFT 草稿等待主管审批。
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.storage import DocStore, TTLCache, json_write

SITE_ALIAS = {"华东": "East_China", "华南": "South_China", "西南": "Southwest_China",
              "East_China": "East_China", "South_China": "South_China",
              "Southwest_China": "Southwest_China"}


class ErpClient:
    """ERP Mock 客户端（接口契约与工单01一致，支持超时/重试/降级）。"""

    def __init__(self) -> None:
        base = json.loads((CONFIG.INTEGRATION_DIR / "erp_spare_mock.json").read_text(encoding="utf-8"))
        extra = json.loads((CONFIG.DATA_DIR / "integration" / "erp_overrides.json").read_text(encoding="utf-8"))
        self.items = {i["part_no"]: i for i in base["items"]}
        for i in extra["items"]:
            self.items[i["part_no"]] = i
        self.cache = TTLCache(ttl_s=300)
        self.store = DocStore()

    @staticmethod
    def _local_stock(item: Dict, site: str) -> int:
        if SITE_ALIAS.get(site, site) == "East_China":
            return int(item.get("local_stock", 0))
        for cw in item.get("cross_warehouse", []):
            if cw.get("site") == SITE_ALIAS.get(site, site):
                return int(cw.get("stock", 0))
        return 0

    def query(self, part_no: str, site: str = "华东") -> Dict:
        key = f"{part_no}|{site}"
        cached = self.cache.get(key, CONFIG.config_version())
        if cached:
            cached["cache_hit"] = True
            return cached
        item = self.items.get(part_no)
        if not item:
            return {"part_no": part_no, "name": None, "local_stock": None,
                    "safety_stock": None, "is_shortage": None, "bin_location": None,
                    "cross_warehouse": [], "stock_status": "UNKNOWN",
                    "stock_data_status": "UNKNOWN", "error": "备件编码不存在",
                    "source": "ERP(mock)", "timestamp": datetime.now().isoformat(timespec="seconds")}
        local = self._local_stock(item, site)
        safety = int(item.get("safety_stock", 0))
        is_shortage = local <= 0
        cross = []
        for cw in item.get("cross_warehouse", []):
            if cw.get("site") != SITE_ALIAS.get(site, site):
                cross.append({"site": cw["site"], "stock": cw.get("stock", 0),
                              "eta_days": cw.get("eta_days")})
        result = {
            "part_no": part_no, "name": item.get("name"), "model": item.get("model"),
            "local_stock": local, "safety_stock": safety, "is_shortage": is_shortage,
            "bin_location": item.get("bin_location") if local > 0 else None,
            "cross_warehouse": cross,
            "stock_status": "OUT" if is_shortage else ("LOW" if local < safety else "INSTOCK"),
            "stock_data_status": "MOCK", "site": site,
            "source": "ERP(mock)", "timestamp": datetime.now().isoformat(timespec="seconds"),
            "cache_hit": False,
        }
        self.cache.set(key, dict(result), CONFIG.config_version())
        self.store.put("erp_queries", key.replace("|", "_"), result)
        return result

    async def query_async(self, part_no: str, site: str = "华东") -> Dict:
        last_error = None
        for attempt in range(CONFIG.ERP_RETRY + 1):
            try:
                return await asyncio.wait_for(asyncio.to_thread(self.query, part_no, site),
                                              timeout=CONFIG.ERP_TIMEOUT_S)
            except Exception as exc:
                last_error = str(exc)
                await asyncio.sleep(0.05 * (2 ** attempt))
        return {"part_no": part_no, "name": None, "local_stock": None, "safety_stock": None,
                "is_shortage": None, "bin_location": None, "cross_warehouse": [],
                "stock_status": "UNKNOWN", "stock_data_status": "UNAVAILABLE",
                "error": last_error, "source": "ERP(mock)",
                "timestamp": datetime.now().isoformat(timespec="seconds")}

    async def query_many(self, part_nos: List[str], site: str = "华东") -> Dict:
        t0 = time.perf_counter()
        results = await asyncio.gather(*(self.query_async(p, site) for p in part_nos))
        return {"items": results, "concurrency": len(part_nos),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
                "p95_ms": round(max([0.0] + [r.get("elapsed_ms", 0) for r in results]), 2)}

    def query_many_sync(self, part_nos: List[str], site: str = "华东") -> Dict:
        return asyncio.run(self.query_many(part_nos, site))

    def transfer_draft(self, item: Dict, quantity: int = 1) -> Optional[Dict]:
        if not item.get("is_shortage"):
            return None
        source = next((c for c in item.get("cross_warehouse", []) if c.get("stock", 0) >= quantity), None)
        return {
            "draft_id": f"TR-DRAFT-{item['part_no']}-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            "part_no": item["part_no"], "quantity": quantity, "from_site": source["site"] if source else None,
            "to_site": item.get("site", "华东"), "eta_days": source.get("eta_days") if source else None,
            "status": "DRAFT", "requires_approval": True,
            "note": "仅生成调拨申请草稿，未经维修主管确认不得提交正式调拨",
            "data_status": "MOCK",
        }

    def enrich_diagnosis(self, payload: Dict) -> Dict:
        """把 ERP 库存结果回填六要素，并生成缺件预警/调拨草稿。

        同步实现（可在事件循环内调用）：逐项查询并记录耗时，避免嵌套 asyncio.run。
        """
        site = payload.get("fault_classification", {}).get("site_id", "华东")
        parts = [s["part_no"] for s in payload.get("required_spares", [])]
        if not parts:
            return {"required_spares": [], "transfer_drafts": [], "dispatch_blocked": False}
        t0 = time.perf_counter()
        items = [self.query(p, site) for p in parts]
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        enriched, drafts, blocked = [], [], False
        for item in items:
            if item.get("stock_status") == "UNKNOWN":
                blocked = True
            enriched.append({
                "part_no": item["part_no"], "part_name": item.get("name") or "未知备件",
                "quantity": 1, "bin_location": item.get("bin_location"),
                "stock_status": item.get("stock_status", "UNKNOWN"),
                "local_stock": item.get("local_stock") or 0,
                "is_shortage": bool(item.get("is_shortage")),
                "spare_alert": "备件缺失预警" if item.get("is_shortage") else "NONE",
                "source": item.get("source"), "timestamp": item.get("timestamp"),
                "data_status": item.get("stock_data_status", "UNKNOWN"),
            })
            draft = self.transfer_draft(item)
            if draft:
                drafts.append(draft)
        return {"required_spares": enriched, "transfer_drafts": drafts,
                "dispatch_blocked": blocked, "erp_elapsed_ms": elapsed}

    def contract_test(self) -> Dict:
        parts = list(self.items.keys())
        rows, ok = [], 0
        required = {"part_no", "name", "local_stock", "safety_stock", "is_shortage",
                    "bin_location", "cross_warehouse", "stock_status", "stock_data_status"}
        for p in parts:
            r = self.query(p, "华东")
            passed = required.issubset(r.keys()) and r["stock_data_status"] in {"MOCK", "REAL"}
            ok += int(passed)
            rows.append({"part_no": p, "passed": passed})
        return {"total": len(parts), "passed": ok, "rate": round(ok / max(1, len(parts)), 4),
                "passed_target": ok == len(parts), "details": rows}
