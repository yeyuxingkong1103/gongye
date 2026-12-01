# -*- coding: utf-8 -*-
"""智能工单生成、ERP/EAM集成与业务闭环：服务入口（FastAPI）。"""
import json
from pathlib import Path
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="IFD-Agent · 工单七", version="1.0.0")
api = app


@app.get("/health")
def health():
    return {"status": "ok", "order": "03-4", "service": "智能工单生成、ERP/E"}


@app.get("/capabilities")
def capabilities():
    p = ROOT / "output" / "capabilities.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"items": []}


@app.get("/metrics")
def metrics():
    p = ROOT / "output" / "metrics.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
