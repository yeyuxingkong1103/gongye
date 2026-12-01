# -*- coding: utf-8 -*-
"""工业设备故障智能诊断Agent私有化部署、推理加速与多端交付：服务入口（FastAPI）。"""
import json
from pathlib import Path
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="IFD-Agent · 工单八", version="1.0.0")
api = app


@app.get("/health")
def health():
    return {"status": "ok", "order": "04", "service": "工业设备故障智能诊断Ag"}


@app.get("/capabilities")
def capabilities():
    p = ROOT / "output" / "capabilities.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"items": []}


@app.get("/metrics")
def metrics():
    p = ROOT / "output" / "metrics.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
