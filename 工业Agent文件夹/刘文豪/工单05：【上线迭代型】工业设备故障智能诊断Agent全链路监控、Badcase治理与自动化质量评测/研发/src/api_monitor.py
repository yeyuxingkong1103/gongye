"""工单9（05）—— 监控与质量门禁 API（FastAPI）。

提供 Trace 查询、监控面板、Badcase 列表、告警与一键评测门禁。
启动：uvicorn api_monitor:app --port 8009
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI                  # noqa: E402
from monitor import AlertEngine, TraceStore  # noqa: E402
from badcase import BadcaseManager           # noqa: E402

app = FastAPI(title="工单9 监控与质量门禁 API", version="1.0.0")
_traces = TraceStore()
_alerts = AlertEngine()
_badcases = BadcaseManager()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "traces": len(_traces.records)}


@app.get("/api/trace/{trace_id}")
def get_trace(trace_id: str) -> dict:
    rec = _traces.get(trace_id)
    return rec.to_dict() if rec else {"error": "trace 不存在"}


@app.get("/api/trace")
def query_trace(device_id: Optional[str] = None, fault_code: Optional[str] = None,
                workorder_id: Optional[str] = None) -> dict:
    recs = _traces.query(device_id=device_id, fault_code=fault_code, workorder_id=workorder_id)
    return {"count": len(recs), "records": [r.to_dict() for r in recs]}


@app.get("/api/dashboard")
def dashboard() -> dict:
    return _traces.dashboard()


@app.get("/api/badcases")
def badcases() -> dict:
    return {"open": _badcases.list_open(), "stats": _badcases.stats()}


@app.post("/api/eval/gate")
def eval_gate(limit: int = 10) -> dict:
    """一键评测 + 质量门禁判定。"""
    from eval_gate import EvalGate
    report = EvalGate().run("golden", "full", limit)
    return {"verdict": report["gate"]["verdict"], "ci_status": report["gate"]["ci_status"],
            "rag": report["rag"], "agent": report["agent"],
            "safety": report["safety"], "reason": report["gate"]["reason"]}
