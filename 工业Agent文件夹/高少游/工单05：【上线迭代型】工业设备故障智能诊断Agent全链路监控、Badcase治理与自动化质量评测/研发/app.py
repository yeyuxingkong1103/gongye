# -*- coding: utf-8 -*-
"""全链路监控、Badcase治理与自动化质量评测：服务入口（FastAPI）。"""
import json
from pathlib import Path
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="IFD-Agent · 工单九", version="1.0.0")
api = app


@app.get("/health")
def health():
    return {"status": "ok", "order": "05", "service": "全链路监控、Badcas"}


@app.get("/capabilities")
def capabilities():
    p = ROOT / "output" / "capabilities.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"items": []}


@app.get("/metrics")
def metrics():
    p = ROOT / "output" / "metrics.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
