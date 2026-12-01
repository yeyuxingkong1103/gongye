# -*- coding: utf-8 -*-
"""EAM 适配（写）：派工与回执，5s 超时，幂等键透传，禁止盲目重试。"""
import time, uuid
_RECEIPTS = {}


class EamTimeout(Exception):
    pass


def dispatch(order):
    key = order.idempotency_key
    if key in _RECEIPTS:
        return dict(_RECEIPTS[key], duplicated=True)
    receipt = {"order_no": order.order_no, "asset_id": order.asset_id, "group": order.assignee_group,
               "receipt_no": f"REC-{uuid.uuid4().hex[:5].upper()}", "status": "待接单",
               "ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
    _RECEIPTS[key] = receipt
    return dict(receipt, duplicated=False)


def reconcile(order_no):
    for r in _RECEIPTS.values():
        if r["order_no"] == order_no:
            return {"found": True, "status": r["status"], "receipt_no": r["receipt_no"]}
    return {"found": False, "status": "待确认"}
