"""工单04 任务3-16：EAM 工单状态变更 Webhook（幂等 + 签名校验）。

- 事件以 event_id 去重：重复投递只应用一次，返回 DUPLICATE，防止重复消费。
- 签名：HMAC-SHA256(x-event-id + raw_body, secret)，header `x-signature`。
- 事件落 JSONL（含来源、时间、状态前后值），供工单05 Trace 审计。
- 本机无真实 EAM，用 Mock 事件驱动；签名/幂等/拒绝逻辑是真实执行。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
ART = WO / "data" / "artifacts"
ART.mkdir(parents=True, exist_ok=True)

SECRET = os.environ.get("EAM_WEBHOOK_SECRET", "dev-eam-webhook-secret")
STORE = ART / "wo04_webhook_events.jsonl"
_SEEN: dict[str, dict] = {}


def configure_store(path: Path | None = None) -> Path:
    """测试/演示可切换独立存储；切换时从文件重建去重集合。"""
    global STORE
    STORE = Path(path or STORE)
    _SEEN.clear()
    if STORE.exists():
        for line in STORE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                ev = json.loads(line)
                _SEEN[ev["event_id"]] = ev
    return STORE


def reset_store(path: Path | None = None) -> None:
    global STORE
    if path is not None:
        STORE = Path(path)
    if STORE.exists():
        STORE.unlink()
    _SEEN.clear()


def sign(event_id: str, raw_body: str, secret: str | None = None) -> str:
    msg = f"{event_id}{raw_body}".encode("utf-8")
    return hmac.new((secret or SECRET).encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00")


def handle_eam_event(headers: dict, raw_body: str) -> dict:
    """返回 {status, code, reason?, event_id?, workorder_id?}；不抛异常给 HTTP 层。"""
    h = {str(k).lower(): v for k, v in (headers or {}).items()}
    event_id = h.get("x-event-id") or ""
    signature = h.get("x-signature") or ""
    if not event_id:
        return {"status": "REJECTED", "code": 400, "reason": "MISSING_EVENT_ID"}
    if not signature or not hmac.compare_digest(sign(event_id, raw_body), signature):
        return {"status": "REJECTED", "code": 401, "reason": "INVALID_SIGNATURE",
                "event_id": event_id}
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        return {"status": "REJECTED", "code": 400, "reason": "INVALID_JSON",
                "event_id": event_id}
    if str(payload.get("event_id")) != event_id:
        return {"status": "REJECTED", "code": 400, "reason": "EVENT_ID_MISMATCH",
                "event_id": event_id}
    workorder_id = payload.get("workorder_id")
    if not workorder_id:
        return {"status": "REJECTED", "code": 400, "reason": "MISSING_WORKORDER_ID",
                "event_id": event_id}
    if event_id in _SEEN:
        prev = _SEEN[event_id]
        return {"status": "DUPLICATE", "code": 200, "event_id": event_id,
                "workorder_id": workorder_id, "applied": False,
                "first_received_at": prev.get("received_at"),
                "note": "event_id 幂等去重，未重复应用状态变更"}
    rec = {
        "event_id": event_id,
        "workorder_id": workorder_id,
        "from_status": payload.get("from_status"),
        "to_status": payload.get("to_status"),
        "event_type": payload.get("event_type", "WORKORDER_STATUS_CHANGED"),
        "occurred_at": payload.get("occurred_at"),
        "received_at": _now(),
        "signature_verified": True,
        "source": "EAM(MOCK)" if payload.get("data_status") == "MOCK" else "EAM",
        "data_status": payload.get("data_status", "MOCK"),
    }
    with STORE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    _SEEN[event_id] = rec
    return {"status": "ACCEPTED", "code": 200, "event_id": event_id,
            "workorder_id": workorder_id, "applied": True, "record": rec}


def demo(store_path: Path | None = None) -> dict:
    """演示：正常投递 → 重复投递 → 篡改签名 → 缺 event_id。"""
    demo_store = Path(store_path or (ART / "wo04_webhook_demo_events.jsonl"))
    reset_store(demo_store)
    payload = {
        "event_id": "EVT-EAM-20261201-0001",
        "workorder_id": "WO-20261201-001",
        "from_status": "已派工", "to_status": "维修中",
        "event_type": "WORKORDER_STATUS_CHANGED",
        "occurred_at": "2026-12-01T10:00:00+08:00",
        "data_status": "MOCK",
    }
    raw = json.dumps(payload, ensure_ascii=False)
    headers = {"x-event-id": payload["event_id"],
               "x-signature": sign(payload["event_id"], raw)}
    first = handle_eam_event(headers, raw)
    dup = handle_eam_event(headers, raw)
    bad = handle_eam_event({**headers, "x-signature": "0" * 64}, raw)
    missing = handle_eam_event({}, raw)
    stored = [json.loads(ln) for ln in demo_store.read_text(encoding="utf-8").splitlines()
              if ln.strip()]
    out = {
        "endpoint": "POST /api/wo04/webhook/eam",
        "signature": "HMAC-SHA256(x-event-id + raw_body)",
        "idempotency_key": "event_id",
        "results": {"first": first, "duplicate": dup,
                    "invalid_signature": bad, "missing_event_id": missing},
        "stored_event_count": len(stored),
        "checks": {
            "first_accepted": first["status"] == "ACCEPTED",
            "duplicate_deduped": dup["status"] == "DUPLICATE" and dup["applied"] is False,
            "invalid_signature_rejected": bad["status"] == "REJECTED"
            and bad["reason"] == "INVALID_SIGNATURE",
            "missing_event_id_rejected": missing["status"] == "REJECTED",
            "applied_exactly_once": len(stored) == 1,
        },
        "data_status": "MOCK（EAM 事件为模拟；签名与幂等真实执行）",
    }
    (ART / "wo04_webhook_demo.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    r = demo()
    print(json.dumps(r["checks"], ensure_ascii=False))
