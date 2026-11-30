"""工单6（03-3）—— 诊断 Agent API（FastAPI）。

提供结构化诊断接口与 Trace 回放，供 JMeter 压测与工单07/09 调用。
启动：uvicorn api_agent:app --port 8006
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
from pydantic import BaseModel, Field        # noqa: E402
from diagnosis_agent import DiagnosisAgent   # noqa: E402

app = FastAPI(title="工业故障诊断 Agent API", version="1.0.0")
_agent: Optional[DiagnosisAgent] = None


class DiagnoseRequest(BaseModel):
    query: str = Field(..., description="故障描述/工业短码")
    device_id: str = Field("EQ-PORT-CRANE-03")
    session_id: str = Field("API-SESSION")


def get_agent() -> DiagnosisAgent:
    global _agent
    if _agent is None:
        _agent = DiagnosisAgent()
    return _agent


@app.get("/health")
def health() -> dict:
    a = get_agent()
    return {"status": "ok", "chunks": len(a.retriever.chunks)}


@app.post("/api/agent/diagnose")
async def diagnose(req: DiagnoseRequest) -> dict:
    """结构化诊断：返回六要素 JSON + 置信度依据 + Trace。"""
    agent = get_agent()
    diagnosis = await agent.run_async(req.query, req.device_id, req.session_id)
    return {
        "diagnosis": diagnosis.to_dict(),
        "confidence_components": agent.last_state.confidence.components,
        "confidence_rationale": agent.last_state.confidence.rationale,
        "fusion": agent.last_state.fusion.to_dict(),
        "trace": agent.last_trace,
    }
