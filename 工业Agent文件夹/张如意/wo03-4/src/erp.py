"""ERP 备件查询 / 跨仓调拨 Agent 工具（全 MOCK，data_status=MOCK）。

- 本地库存 / 安全库存 / 跨仓库存 / 到货时间 4 路 asyncio.gather 并发；记录并发度与 p95。
- 超时 → 有限重试 → Fallback「库存未知」并阻断自动派工；绝不假定库存充足。
- local_stock<=0 且 is_shortage=True：缺件预警 + 跨仓调拨草稿（草稿 ≠ 正式提交）。
- 扣库存 / 正式调拨为写操作：无授权一律拒绝并告警；MOCK 不改动真实库存表。
"""
from __future__ import annotations

import asyncio
import math
import time

from common.config import MOCK
from common.tools import SPARES, erp_inventory

from schema import now_iso
from security import require_permission
from storage import log_alert

QUERY_TIMEOUT = 5
QUERY_RETRY = 2
CONCURRENCY_PER_PART = 4

# MOCK 写操作留痕（不改 SPARES 原始值）
DEDUCTIONS: list[dict] = []
TRANSFERS: list[dict] = []


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(float(v) for v in values)
    idx = max(0, math.ceil(0.95 * len(s)) - 1)
    return round(s[idx], 3)


async def _with_retry(fn, *, fault: str | None, timeout: int, retry: int):
    """返回 (value, attempts)；失败返回 (None, attempts)。"""
    attempts = 0
    for i in range(retry + 1):
        attempts += 1
        if fault == "timeout":
            await asyncio.sleep(0.002)  # 压缩退避，生产配置为 timeout 秒
            continue
        try:
            return await asyncio.wait_for(fn(), timeout=timeout), attempts
        except (asyncio.TimeoutError, Exception):  # noqa: BLE001
            if i >= retry:
                break
            await asyncio.sleep(0.002)
    return None, attempts


async def query_spare_inventory(
    part_no: str,
    site_id: str = "East_China",
    *,
    fault: str | None = None,
    timeout: int = QUERY_TIMEOUT,
    retry: int = QUERY_RETRY,
) -> dict:
    """4 路并发查询单物料；异常时返回库存未知 + 阻断派工。"""
    t0 = time.perf_counter()

    def base():
        return erp_inventory(part_no, site_id)

    # 4 路并发：本地库存 / 安全库存 / 跨仓库存 / 到货时间
    async def local():
        d, att = await _with_retry(lambda: asyncio.to_thread(base), fault=fault, timeout=timeout, retry=retry)
        return d.get("local_stock") if d else None, att

    async def safety():
        d, att = await _with_retry(lambda: asyncio.to_thread(base), fault=fault, timeout=timeout, retry=retry)
        return d.get("safety_stock") if d else None, att

    async def cross():
        d, att = await _with_retry(lambda: asyncio.to_thread(base), fault=fault, timeout=timeout, retry=retry)
        return d.get("cross_warehouse", []) if d else [], att

    async def eta():
        d, att = await _with_retry(lambda: asyncio.to_thread(base), fault=fault, timeout=timeout, retry=retry)
        cw = d.get("cross_warehouse", []) if d else []
        return (cw[0]["eta_days"] if cw else None), att

    results = await asyncio.gather(local(), safety(), cross(), eta())
    (local_stock, a1), (safety_stock, a2), (cross_wh, a3), (eta_days, a4) = results
    attempts = max(a1, a2, a3, a4)
    latency_ms = round((time.perf_counter() - t0) * 1000, 3)

    if local_stock is None:  # Fallback：库存未知，阻断派工
        return {
            "part_no": part_no, "site_id": site_id, "status": "fallback",
            "reason": "ERP_TIMEOUT", "attempts": attempts,
            "local_stock": None, "safety_stock": None, "cross_warehouse": [],
            "eta_days": None, "is_shortage": None, "stock_status": "库存未知",
            "blocks_dispatch": True, "shortage_warning": False, "transfer_draft": None,
            "data_status": MOCK, "source": "ERP(MOCK-FALLBACK)",
            "timestamp": now_iso(), "latency_ms": latency_ms,
            "concurrency": CONCURRENCY_PER_PART,
            "note": "ERP 异常，不得假定库存充足；自动派工已阻断（工程红线）。",
        }

    is_shortage = bool(local_stock <= 0 or local_stock < safety_stock)
    shortage_warning = bool(local_stock <= 0 and is_shortage)
    draft = None
    if shortage_warning:
        draft = {
            "draft_id": f"TR-{part_no}-{site_id}",
            "part_no": part_no, "from_site": cross_wh[0]["site"] if cross_wh else None,
            "to_site": site_id, "quantity": max(1, safety_stock - local_stock),
            "eta_days": eta_days, "status": "DRAFT", "requires_approval": True,
            "data_status": MOCK,
        }
    inv = SPARES.get(part_no, {})
    return {
        "part_no": part_no, "site_id": site_id, "status": "ok",
        "name": inv.get("name", ""), "local_stock": local_stock,
        "safety_stock": safety_stock, "bin_location": inv.get("bin_location"),
        "cross_warehouse": cross_wh, "eta_days": eta_days,
        "is_shortage": is_shortage, "stock_status": "SHORTAGE" if is_shortage else "AVAILABLE",
        "blocks_dispatch": is_shortage,  # 缺件 / 未知均阻断自动派工
        "shortage_warning": shortage_warning, "transfer_draft": draft,
        "attempts": attempts, "data_status": MOCK, "source": "ERP(MOCK)",
        "timestamp": now_iso(), "latency_ms": latency_ms,
        "concurrency": CONCURRENCY_PER_PART,
    }


async def query_spares(
    parts: list[str], site_id: str = "East_China", *, fault: str | None = None,
    timeout: int = QUERY_TIMEOUT, retry: int = QUERY_RETRY,
) -> dict:
    """批量并发查询（每个物料内部再 4 路并发）。"""
    t0 = time.perf_counter()
    items = await asyncio.gather(*[
        query_spare_inventory(p, site_id, fault=fault, timeout=timeout, retry=retry)
        for p in parts
    ])
    total_ms = round((time.perf_counter() - t0) * 1000, 3)
    per_part = [i["latency_ms"] for i in items]
    return {
        "items": list(items),
        "part_count": len(parts),
        "concurrency": CONCURRENCY_PER_PART * max(1, len(parts)),
        "p95_ms": _p95(per_part),
        "total_ms": total_ms,
        "blocked": any(i["blocks_dispatch"] for i in items),
        "shortage_count": sum(1 for i in items if i["shortage_warning"]),
        "data_status": MOCK,
    }


def run_async(coro):
    """同步入口：检测运行中事件循环，避免 uvicorn loop 冲突。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def query_spares_sync(parts: list[str], site_id: str = "East_China", **kw) -> dict:
    return run_async(query_spares(parts, site_id, **kw))


def deduct_inventory(part_no: str, quantity: int, user: str, *, approved: bool = False,
                     workorder_id: str | None = None) -> dict:
    """写操作：权限 + 主管审批双门禁；MOCK 不真正扣减。"""
    perm = require_permission(user, "deduct_inventory")
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"],
                "data_status": MOCK}
    if not approved:
        rec = log_alert("APPROVAL_REQUIRED", user, "deduct_inventory",
                        {"part_no": part_no, "quantity": quantity})
        return {"ok": False, "reason": "APPROVAL_REQUIRED", "alert": rec["kind"],
                "data_status": MOCK}
    rec = {"part_no": part_no, "quantity": quantity, "user": user,
           "workorder_id": workorder_id, "approved_by": user, "at": now_iso(),
           "data_status": MOCK, "note": "MOCK 扣减留痕，未改动真实库存"}
    DEDUCTIONS.append(rec)
    return {"ok": True, "record": rec, "data_status": MOCK}


def create_transfer(draft: dict, user: str, *, approved: bool = False) -> dict:
    """正式跨仓调拨：仅草稿不可直接提交；权限+审批双门禁。"""
    perm = require_permission(user, "transfer")
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"],
                "data_status": MOCK}
    if not approved:
        rec = log_alert("APPROVAL_REQUIRED", user, "transfer", {"draft_id": draft.get("draft_id")})
        return {"ok": False, "reason": "APPROVAL_REQUIRED", "alert": rec["kind"],
                "data_status": MOCK}
    rec = {**draft, "status": "SUBMITTED", "submitted_by": user,
           "submitted_at": now_iso(), "data_status": MOCK}
    TRANSFERS.append(rec)
    return {"ok": True, "record": rec, "data_status": MOCK}
