"""
工单03-4 ERP 备件库存查询与跨仓调拨工具。

工程要点：
1. 异步并发：本地库存、安全库存、库位、跨仓库存、到货时间并发查询；
2. 异常治理：超时 + 有限重试，失败返回「库存状态未知」，并阻断自动派工；
3. 缺件：local_stock<=0 且 is_shortage=true 时生成调拨申请草稿（仅草稿，需审批）；
4. 缓存：查询结果写 MongoDB（带来源与时间戳），热数据入 Redis（TTL + 版本失效）；
5. 工程红线：未经授权不得扣减库存或提交正式调拨。
"""
import asyncio
import json
import statistics
import time
from datetime import datetime
from typing import Dict, List

from app import config
from app.storage import get_stores

INVENTORY_FILE = config.DATA_DIR / "erp_inventory.json"
_latencies: List[float] = []


def _load_inventory() -> Dict:
    return json.loads(INVENTORY_FILE.read_text(encoding="utf-8"))


async def _simulate_query(fn, timeout: float, retry: int):
    """带超时与指数退避重试的异步查询包装。"""
    last_error = None
    for attempt in range(retry + 1):
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), timeout=timeout)
        except Exception as exc:
            last_error = exc
            await asyncio.sleep(0.1 * (2 ** attempt))
    raise RuntimeError(f"ERP 查询失败：{last_error}")


class ERPService:
    """ERP 工具服务。"""

    def __init__(self):
        self.stores = get_stores()
        self.log_file = config.LOG_DIR / "erp_calls.jsonl"

    def _log(self, payload: Dict) -> None:
        with open(self.log_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    async def query_spare_inventory(self, part_no: str, site_id: str, scenario: str = "normal") -> Dict:
        """并发查询某备件在某基地的完整库存信息。"""
        started = time.perf_counter()
        await asyncio.sleep(0.02)  # 模拟 ERP 网关网络耗时，用于并发优化对比
        cache_key = f"erp:inv:{part_no}:{site_id}"
        cached = self.stores.cache.get(cache_key) if scenario == "normal" else None
        if cached:
            return {**cached, "cache_hit": True}

        inventory = _load_inventory()
        item = next((row for row in inventory["items"] if row["part_no"] == part_no), None)
        if not item:
            return {"part_no": part_no, "site_id": site_id, "stock_status": "UNKNOWN",
                    "is_shortage": None, "error": "物料编码不存在", "data_status": "MOCK"}

        def local_stock():
            return item["stocks"].get(site_id, {}).get("qty", 0)

        def safety_stock():
            return item["safety_stock"]

        def bin_location():
            return item["stocks"].get(site_id, {}).get("bin")

        def cross_warehouse():
            return [{"site": site, "stock": info["qty"], "eta_days": item["eta_days"].get(site, 3.0)}
                    for site, info in item["stocks"].items() if site != site_id and info["qty"] > 0]

        def eta():
            return item["eta_days"]

        tasks = [local_stock, safety_stock, bin_location, cross_warehouse, eta]
        try:
            if scenario == "fail":
                raise asyncio.TimeoutError("注入 ERP 接口超时")
            results = await asyncio.gather(*[
                _simulate_query(task, config.ERP_TIMEOUT, config.ERP_RETRY) for task in tasks
            ])
            local, safety, bin_loc, cross, eta_map = results
        except Exception as exc:
            # 工程红线：接口异常时返回未知，绝不假定库存充足
            result = {"part_no": part_no, "site_id": site_id, "name": item["name"],
                      "local_stock": None, "safety_stock": None, "is_shortage": None,
                      "bin_location": None, "cross_warehouse": [], "stock_status": "UNKNOWN",
                      "block_dispatch": True, "error": str(exc), "data_status": "MOCK",
                      "source": "ERP(Mock)", "checked_at": datetime.now().isoformat()}
            self._log({"ts": datetime.now().isoformat(), "action": "query_spare_inventory",
                       "part_no": part_no, "site_id": site_id, "status": "FALLBACK", "error": str(exc)})
            return result

        is_shortage = local is not None and local <= 0
        stock_status = "SHORTAGE" if is_shortage else ("LOW" if local < safety else "SUFFICIENT")
        elapsed = (time.perf_counter() - started) * 1000
        _latencies.append(elapsed)
        result = {
            "part_no": part_no, "name": item["name"], "site_id": site_id,
            "local_stock": local, "safety_stock": safety, "is_shortage": is_shortage,
            "bin_location": bin_loc, "cross_warehouse": cross,
            "eta_days": eta_map, "stock_status": stock_status,
            "block_dispatch": False, "stock_data_status": "MOCK", "data_status": "MOCK",
            "source": "ERP(Mock)", "checked_at": datetime.now().isoformat(),
            "concurrency": min(config.ERP_CONCURRENCY, len(tasks)),
            "elapsed_ms": round(elapsed, 2), "cache_hit": False,
        }
        self.stores.cache.set(cache_key, result, ttl=120)
        self._log({"ts": datetime.now().isoformat(), "action": "query_spare_inventory",
                   "part_no": part_no, "site_id": site_id, "status": "OK", "raw": result})
        return result

    def build_transfer_draft(self, inventory: Dict, target_site: str, quantity: int = 1) -> Dict:
        """缺件时生成跨仓调拨草稿（DRAFT，需主管审批，不直接提交）。"""
        candidates = [row for row in inventory.get("cross_warehouse", []) if row["stock"] >= quantity]
        if not candidates:
            return {"status": "NO_SOURCE", "message": "其他基地也无可用库存，需采购"}
        best = min(candidates, key=lambda row: row["eta_days"])
        draft = {
            "transfer_id": "TR-" + datetime.now().strftime("%Y%m%d%H%M%S"),
            "part_no": inventory["part_no"], "part_name": inventory.get("name", ""),
            "quantity": quantity, "from_site": best["site"], "to_site": target_site,
            "eta_days": best["eta_days"], "status": "DRAFT",
            "requires_approval": True, "data_status": "MOCK",
            "created_at": datetime.now().isoformat(),
        }
        self.stores.cache.push("transfer:drafts", draft)
        self.stores.cache.set(f"erp:transfer:{draft['transfer_id']}", draft, ttl=3600)
        return draft

    async def query_many(self, spares: List[Dict], site_id: str,
                         scenario: str = "normal") -> List[Dict]:
        """并发查询多个备件，返回结果列表并记录 p95；scenario=fail 时统一走异常降级。"""
        tasks = [self.query_spare_inventory(spare["part_no"], site_id, scenario)
                 for spare in spares]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        output = []
        for spare, result in zip(spares, results):
            if isinstance(result, Exception):
                output.append({"part_no": spare["part_no"], "stock_status": "UNKNOWN",
                               "block_dispatch": True, "error": str(result), "data_status": "MOCK"})
            else:
                output.append(result)
        return output

    def latency_stats(self) -> Dict:
        """ERP 查询时延统计（P50 / P95 / P99）。"""
        if not _latencies:
            return {"count": 0}
        ordered = sorted(_latencies)
        return {
            "count": len(ordered),
            "p50_ms": round(statistics.median(ordered), 2),
            "p95_ms": round(ordered[int(len(ordered) * 0.95) - 1], 2),
            "p99_ms": round(ordered[int(len(ordered) * 0.99) - 1], 2),
            "max_ms": round(ordered[-1], 2),
        }


_service = None


def get_erp() -> ERPService:
    global _service
    if _service is None:
        _service = ERPService()
    return _service
