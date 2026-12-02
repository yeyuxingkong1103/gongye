"""工单04 补强：EAM Webhook HMAC 验签 + event_id 幂等去重。"""
import json
import sys
from pathlib import Path

DELIVERY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DELIVERY))

from wo04.src import webhook  # noqa: E402


def test_webhook_accepts_once_and_dedupes(tmp_path):
    store = tmp_path / "events.jsonl"
    webhook.reset_store(store)
    payload = {
        "event_id": "EVT-TEST-001", "workorder_id": "WO-20261201-001",
        "from_status": "已派工", "to_status": "维修中",
        "event_type": "WORKORDER_STATUS_CHANGED", "data_status": "MOCK",
    }
    raw = json.dumps(payload, ensure_ascii=False)
    headers = {"x-event-id": payload["event_id"],
               "x-signature": webhook.sign(payload["event_id"], raw)}
    first = webhook.handle_eam_event(headers, raw)
    dup = webhook.handle_eam_event(headers, raw)
    assert first["status"] == "ACCEPTED" and first["applied"] is True
    assert dup["status"] == "DUPLICATE" and dup["applied"] is False
    assert dup["first_received_at"] == first["record"]["received_at"]
    lines = [ln for ln in store.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1  # 重复投递未重复应用
    stored = json.loads(lines[0])
    assert stored["event_id"] == "EVT-TEST-001"
    assert stored["to_status"] == "维修中"
    assert stored["signature_verified"] is True


def test_webhook_rejects_bad_signature_and_missing_event_id(tmp_path):
    webhook.reset_store(tmp_path / "events.jsonl")
    payload = {"event_id": "EVT-TEST-002", "workorder_id": "WO-20261201-002"}
    raw = json.dumps(payload)
    bad = webhook.handle_eam_event(
        {"x-event-id": "EVT-TEST-002", "x-signature": "f" * 64}, raw)
    assert bad["status"] == "REJECTED" and bad["reason"] == "INVALID_SIGNATURE"
    missing = webhook.handle_eam_event({}, raw)
    assert missing["status"] == "REJECTED" and missing["reason"] == "MISSING_EVENT_ID"
    mismatch = webhook.handle_eam_event(
        {"x-event-id": "EVT-OTHER", "x-signature": webhook.sign("EVT-OTHER", raw)}, raw)
    assert mismatch["status"] == "REJECTED" and mismatch["reason"] == "EVENT_ID_MISMATCH"


def test_webhook_demo_artifact_and_route():
    from wo04 import api
    paths = {r.path for r in api.router.routes}
    assert "/api/wo04/webhook/eam" in paths
    assert "/api/wo04/webhook/demo" in paths
    demo = webhook.demo()
    assert all(demo["checks"].values()), demo["checks"]
    assert demo["stored_event_count"] == 1
    p = DELIVERY / "wo04" / "data" / "artifacts" / "wo04_webhook_demo.json"
    assert p.exists() and p.stat().st_size > 300
