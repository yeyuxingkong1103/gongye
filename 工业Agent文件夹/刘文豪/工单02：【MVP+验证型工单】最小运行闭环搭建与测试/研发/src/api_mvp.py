"""工单02 —— MVP 问答 HTTP 服务（FastAPI）。

为 JMeter 压测与外部调用提供接口；内部复用 MvpRagPipeline。
启动：uvicorn api_mvp:app --host 0.0.0.0 --port 8002
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (ROOT, SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI                 # noqa: E402
from pydantic import BaseModel, Field        # noqa: E402
from mvp_pipeline import MvpRagPipeline      # noqa: E402

app = FastAPI(title="工业故障诊断 MVP API", version="1.0.0")
_pipeline: Optional[MvpRagPipeline] = None


class AnswerRequest(BaseModel):
    """问答请求体。"""
    query: str = Field(..., description="故障描述或工业短码提问")
    top_k: int = Field(3, ge=1, le=10, description="召回数量")


def get_pipeline() -> MvpRagPipeline:
    """惰性初始化并缓存流水线（进程内单例）。"""
    global _pipeline
    if _pipeline is None:
        _pipeline = MvpRagPipeline()
        _pipeline.build_index()
    return _pipeline


@app.get("/health")
def health() -> dict:
    """健康检查。"""
    p = get_pipeline()
    return {"status": "ok", "chunks": p.chunk_count}


@app.post("/api/mvp/answer")
def answer(req: AnswerRequest) -> dict:
    """MVP 问答接口：返回回答、Top-K 卡片、耗时与 Token。"""
    return get_pipeline().answer(req.query, req.top_k).to_dict()
