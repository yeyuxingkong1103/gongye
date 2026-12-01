# -*- coding: utf-8 -*-
"""接口契约：SCADA/ERP/EAM/MES/历史库的字段级校验与设备编码归一。"""
import re

REQUIRED_POINT = ["asset_id", "point_code", "ts", "value", "unit", "range", "quality"]
QUALITY = {"GOOD", "BAD", "UNCERTAIN", "STALE"}
ASSET_RE = re.compile(r"^(EQ-[A-Z]{2,8}(?:-[A-Z0-9]{2,10}){1,5})$")
ALIAS = [("GD-3#", "EQ-PORT-CRANE-03"), ("门机3号", "EQ-PORT-CRANE-03"),
         ("TJ-01", "EQ-MINE-HOIST-01"), ("除尘2#", "EQ-MET-FAN-02")]

CONTRACTS = {
    "SCADA": {"protocol": "OPC UA / MQTT", "mode": "read", "timeout_ms": 2000,
              "fields": REQUIRED_POINT},
    "ERP": {"protocol": "REST/OAuth2", "mode": "read", "timeout_ms": 3000,
            "fields": ["material_no", "stock_qty", "safety_stock", "lead_days", "supplier"]},
    "EAM": {"protocol": "REST/mTLS", "mode": "read_write", "timeout_ms": 5000,
            "fields": ["order_no", "asset_id", "assignee", "priority", "status", "receipt"]},
    "MES": {"protocol": "Kafka", "mode": "read", "timeout_ms": 3000,
            "fields": ["line_code", "shift", "downtime_min", "output_qty", "batch_no"]},
    "HISTORIAN": {"protocol": "SQL/JDBC", "mode": "read", "timeout_ms": 5000,
                  "fields": ["point_code", "ts", "value", "quality"]},
}


def normalize_asset_id(raw):
    s = (raw or "").strip()
    for alias, std in ALIAS:
        if alias in s:
            return std
    m = ASSET_RE.match(s.upper())
    return m.group(0) if m else None


def validate_point(p):
    errs = [f"missing:{k}" for k in REQUIRED_POINT if k not in p or p[k] in (None, "")]
    if p.get("unit") not in ("V", "A", "℃", "Hz", "rpm", "mm", "bar", "%", None):
        errs.append("unit:not_allowed")
    if p.get("quality") and p["quality"] not in QUALITY:
        errs.append("quality:invalid")
    rng = p.get("range")
    if rng and (not isinstance(rng, (list, tuple)) or len(rng) != 2 or rng[0] >= rng[1]):
        errs.append("range:invalid")
    if isinstance(p.get("value"), (int, float)) and isinstance(rng, (list, tuple)) and len(rng) == 2:
        if not (rng[0] <= p["value"] <= rng[1]):
            errs.append("value:out_of_range")
    return {"ok": not errs, "errors": errs}


def validate_batch(points):
    bad = [dict(p, errors=validate_point(p)["errors"]) for p in points if not validate_point(p)["ok"]]
    return {"total": len(points), "valid": len(points) - len(bad), "invalid": len(bad),
            "integrity": round((len(points) - len(bad)) / max(1, len(points)) * 100, 1), "bad": bad}


def sample_points(n=140, invalid=5):
    pts = []
    for i in range(n):
        bad = i < invalid
        pts.append({"asset_id": "EQ-PORT-CRANE-03" if not bad else "门机三号",
                    "point_code": f"UDC-{i:03d}",
                    "ts": f"2026-11-27T08:{i % 60:02d}:00+08:00",
                    "value": None if bad and i % 2 else 486 + (i % 20),
                    "unit": "V" if not (bad and i == 1) else "伏",
                    "range": [0, 600] if not (bad and i == 2) else [600, 0],
                    "quality": "GOOD" if not (bad and i == 3) else "OK"})
    return pts
