"""工单3（03-0）—— 端到端综合集成 API。

启动：uvicorn api_e2e:app --port 8003
POST /api/e2e/run {query} 执行 15 动作并返回验收矩阵。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI             # noqa: E402
from pydantic import BaseModel, Field   # noqa: E402
from integration_pipeline import IntegrationPipeline, ERR04_QUERY  # noqa: E402

app = FastAPI(title="工业诊断 E2E 综合集成 API", version="1.0.0")
_pipe = IntegrationPipeline()


class E2ERequest(BaseModel):
    query: str = Field(ERR04_QUERY)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/e2e/run")
def run_e2e(req: E2ERequest) -> dict:
    """执行 15 动作端到端验收。"""
    return _pipe.run(req.query)
