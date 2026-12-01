# -*- coding: utf-8 -*-
"""ERP 适配（只读）：库存/设备查询，3s 超时，失败读缓存并标注 stale。"""
import time

STOCK = {"SP-INV-IGBT-03": {"stock_qty": 2, "safety_stock": 1, "lead_days": 45, "supplier": "S-01"},
         "SP-INV-FUSE-01": {"stock_qty": 12, "safety_stock": 6, "lead_days": 15, "supplier": "S-02"},
         "SP-FAN-24V-01": {"stock_qty": 0, "safety_stock": 2, "lead_days": 20, "supplier": "S-03"}}
_CACHE = {}


def query_stock(material_no, timeout_s=3, fail=False):
    t0 = time.perf_counter()
    if fail:
        cached = _CACHE.get(material_no)
        if cached:
            return dict(cached, stale=True, latency_ms=round((time.perf_counter() - t0) * 1000, 1))
        return {"material_no": material_no, "error": "erp_timeout", "stale": True}
    data = dict(STOCK.get(material_no, {"stock_qty": 0, "safety_stock": 0, "lead_days": 60, "supplier": "-"}),
                material_no=material_no, stale=False,
                latency_ms=round((time.perf_counter() - t0) * 1000, 1))
    _CACHE[material_no] = data
    return data


def available(material_no):
    d = query_stock(material_no)
    return d["stock_qty"] >= 1 and not d.get("stale")
