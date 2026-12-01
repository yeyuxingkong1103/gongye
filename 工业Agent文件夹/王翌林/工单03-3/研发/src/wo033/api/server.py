# -*- coding: utf-8 -*-
"""工单03-3 诊断 Agent HTTP 服务（FastAPI）。

统一响应：{"code": 0, "message": "ok", "data": {...}}
"""
from __future__ import annotations

import json
from typing import Dict, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from ..agent.runner import resume_diagnosis, run_diagnosis
from ..agent.runtime import AgentRuntime
from ..common.config import CONFIG
from ..common.utils import jsonl_read
from ..multi.runner import resume_multi, run_multi

app = FastAPI(title="工业设备故障智能诊断 Agent", version="1.0.0")
app.state.single = None
app.state.multi = None
app.state.sessions: Dict[str, Dict] = {}


class DiagnoseRequest(BaseModel):
    """工单03-3 诊断 Agent HTTP 服务（FastAPI）；集中维护该职责的数据与行为。"""
    query: str = Field(..., description="故障描述/工单文本")
    session_id: str = ""
    device_id: str = ""
    user_role: str = "technician"
    architecture: str = Field("single", pattern="^(single|multi)$")
    mode: str = Field("interactive", pattern="^(interactive|eval)$")
    prompt_mode: str = Field("none", pattern="^(none|compress|compress\\+cache)$")
    scenario: str = "err04_overheat"
    ocr_text: str = ""
    component_id: str = ""


class ReviewRequest(BaseModel):
    """工单03-3 诊断 Agent HTTP 服务（FastAPI）；集中维护该职责的数据与行为。"""
    reviewer: str = "主管"
    role: str = "supervisor"
    approved: bool = True
    comment: str = ""
    architecture: str = Field("single", pattern="^(single|multi)$")


class MemoryQuery(BaseModel):
    """工单03-3 诊断 Agent HTTP 服务（FastAPI）；集中维护该职责的数据与行为。"""
    session_id: str = "S-API"
    device_id: str = "EQ-PORT-CRANE-03"
    query: str = ""
    fault_code: str = "ERR04"


def _single() -> AgentRuntime:
    if app.state.single is None:
        app.state.single = AgentRuntime("single")
    return app.state.single


def _multi() -> AgentRuntime:
    if app.state.multi is None:
        app.state.multi = AgentRuntime("multi")
    return app.state.multi


def _cp_kind(runtime: AgentRuntime) -> str:
    return "sqlite" if getattr(runtime, "async_checkpointer", None) is not None else "memory"


def ok(data) -> dict:
    return {"code": 0, "message": "ok", "data": _clean(data)}


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in {"conn", "full_state"}}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


@app.on_event("startup")
async def _startup() -> None:
    from ..agent.checkpoint import build_async_sqlite_saver

    for runtime, suffix in ((_single(), "single"), (_multi(), "multi")):
        saver, meta = await build_async_sqlite_saver(
            CONFIG.STORE_DIR / f"checkpoints_{suffix}.db")
        runtime.async_checkpointer = saver
        runtime.checkpoint_meta = meta


@app.get("/health")
async def health() -> dict:
    rt = _single()
    return ok({"status": "up", "service": "wo033-diagnosis-agent",
               "config_version": rt.config["config_version"],
               "prompt": rt.prompt["version"], "schema_sha1": rt.schema_meta["sha1"],
               "llm": rt.llm.name, "rag": rt.rag.backend,
               "scada_mode": rt.scada.client.mode,
               "checkpoint": getattr(rt, "checkpoint_meta", {})})


@app.post("/api/v1/diagnose")
async def diagnose(req: DiagnoseRequest) -> dict:
    runtime = _multi() if req.architecture == "multi" else _single()
    common = dict(session_id=req.session_id, device_id=req.device_id,
                  user_role=req.user_role, mode=req.mode, prompt_mode=req.prompt_mode)
    if req.architecture == "multi":
        result = await run_multi(runtime, req.query, checkpointer_kind=_cp_kind(runtime), **common)
    else:
        result = await run_diagnosis(runtime, req.query, checkpointer_kind=_cp_kind(runtime),
                                     scenario=req.scenario, ocr_text=req.ocr_text,
                                     query_metadata={"component_id": req.component_id}, **common)
    app.state.sessions[result["session_id"]] = {
        "architecture": req.architecture, "mode": req.mode,
        "prompt_mode": req.prompt_mode, "scenario": req.scenario,
        "status": result["status"], "trace_id": result["trace_id"],
    }
    return ok({k: v for k, v in result.items() if k != "full_state"})


@app.post("/api/v1/sessions/{session_id}/resume")
async def resume(session_id: str, req: ReviewRequest) -> dict:
    meta = app.state.sessions.get(session_id, {})
    decision = {"reviewer": req.reviewer, "role": req.role, "approved": req.approved,
                "comment": req.comment}
    if meta.get("architecture", req.architecture) == "multi":
        result = await resume_multi(_multi(), session_id, decision,
                                    mode=meta.get("mode", "interactive"),
                                    prompt_mode=meta.get("prompt_mode", "none"),
                                    checkpointer_kind=_cp_kind(_multi()))
    else:
        result = await resume_diagnosis(_single(), session_id, decision,
                                        mode=meta.get("mode", "interactive"),
                                        prompt_mode=meta.get("prompt_mode", "none"),
                                        checkpointer_kind=_cp_kind(_single()),
                                        scenario=meta.get("scenario", "err04_overheat"))
    meta["status"] = result["status"]
    app.state.sessions[session_id] = meta
    return ok({k: v for k, v in result.items() if k != "full_state"})


@app.get("/api/v1/sessions/{session_id}")
async def session_state(session_id: str) -> dict:
    meta = app.state.sessions.get(session_id)
    if not meta:
        raise HTTPException(status_code=404, detail="session 不存在")
    runtime = _multi() if meta["architecture"] == "multi" else _single()
    from ..agent.runner import get_app
    from ..multi.runner import get_multi_app

    app_obj = (get_multi_app(runtime, meta["mode"], meta["prompt_mode"], _cp_kind(runtime))
               if meta["architecture"] == "multi"
               else get_app(runtime, meta["mode"], meta["prompt_mode"], _cp_kind(runtime)))
    snapshot = await app_obj.aget_state({"configurable": {"thread_id": session_id}})
    return ok({"session_id": session_id, "meta": meta, "next": list(snapshot.next),
               "values": snapshot.values})


@app.get("/api/v1/metrics")
async def metrics() -> dict:
    rt = _single()
    return ok({"runtime": rt.info(), "cache": rt.cache.stats(),
               "memory": rt.memory.stats(), "guard": rt.guard.stats(),
               "scada": rt.scada.client.mode,
               "session_count": len(app.state.sessions)})


@app.get("/api/v1/scada/points")
async def scada_points(device_id: str = "EQ-PORT-CRANE-03",
                       scenario: str = "err04_overheat") -> dict:
    result = await _single().scada.fetch_for_device(device_id, scenario)
    return ok(result)


@app.post("/api/v1/memory/query")
async def memory_query(req: MemoryQuery) -> dict:
    return ok(_single().memory.retrieve(req.session_id, req.device_id, req.query,
                                        req.fault_code, top_k=3))


@app.get("/api/v1/traces/{trace_id}")
async def trace(trace_id: str) -> dict:
    for path in sorted(CONFIG.TRACE_DIR.glob("trace_*.jsonl"), reverse=True):
        for row in jsonl_read(path):
            if row.get("trace_id") == trace_id:
                return ok(row)
    raise HTTPException(status_code=404, detail="trace 不存在")


@app.get("/api/v1/eval/summary")
async def eval_summary() -> dict:
    summary = {}
    for name in ("eval_single", "eval_multi", "cost_comparison", "injection_report",
                 "scada_report", "memory_report", "perf_report"):
        path = CONFIG.EVAL_DIR / f"{name}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            summary[name] = data.get("aggregate") or data.get("groups") or {
                k: v for k, v in data.items() if k in
                ("before_defense", "after_defense", "checks", "concurrency", "rows")}
    return ok(summary)


@app.get("/api/v1/safety/rules")
async def safety_rules() -> dict:
    rt = _single()
    return ok({"version": rt.safety.lib.version, "rules": rt.safety.lib.rules,
               "high_risk": rt.safety.lib.high_risk_conditions})
