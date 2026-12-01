"""Trace 查询接口：完整链路、按设备/故障码/工单号检索。"""
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException

from app.observability import tracer
from app.security.auth import authenticate

router = APIRouter(prefix="/api/v1/traces", tags=["链路追踪"])


@router.get("")
def search(device_no: str = "", fault_code: str = "", work_order_id: str = "",
           limit: int = 20, user: Dict = Depends(authenticate)) -> Dict:
    """按业务维度检索 trace。"""
    rows = tracer.search_traces(device_no, fault_code, work_order_id, min(limit, 100))
    return {"code": 200, "message": "success", "data": rows}


@router.get("/{trace_id}")
def detail(trace_id: str, user: Dict = Depends(authenticate)) -> Dict:
    """查看一次请求的完整执行链路、各节点耗时与异常。"""
    data = tracer.get_trace(trace_id)
    if not data:
        raise HTTPException(status_code=404, detail="Trace 不存在或尚未落盘")
    spans = sorted(data["spans"], key=lambda s: s.get("start_ms", 0))
    return {"code": 200, "message": "success", "data": {
        "trace": data["trace"], "spans": spans,
        "resource": tracer.otel_resource(),
        "summary": {
            "total_spans": len(spans),
            "errors": [s for s in spans if s.get("status") == "ERROR"],
            "slowest": max(spans, key=lambda s: s.get("duration_ms", 0)) if spans else None,
        },
    }}
