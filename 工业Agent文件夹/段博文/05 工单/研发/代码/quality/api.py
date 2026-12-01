"""
工单05 质量平台 API（FastAPI，端口 8038）。

提供 Trace 查询、监控指标、告警、Badcase 治理、Golden Set 浏览、
门禁结果与数据飞轮报告；静态 dashboard 由同源服务提供。
"""
import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

import qconfig
from badcase import BadcaseStore
from badcase_factory import BadcaseFactory
from golden import GoldenSet
from trace_store import TraceStore

app = FastAPI(title="工业 Agent 质量平台", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])
store = TraceStore([qconfig.TRACE_DIR, qconfig.TRACE_SAMPLE])
store.load().finalize()


def _latest_report() -> Optional[dict]:
    """读取最新门禁报告。"""
    path = qconfig.REPORT_DIR / "gate-latest.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _report_index() -> list:
    """列出所有门禁报告摘要（按时间倒序）。"""
    out = []
    for path in sorted(qconfig.REPORT_DIR.rglob("QG-*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        out.append({"report_id": data.get("report_id"), "status": data.get("status"),
                    "status_text": data.get("status_text"),
                    "generated_at": data.get("generated_at"),
                    "mode": data.get("mode"), "path": str(path),
                    "reasons": data.get("reasons", [])})
    return out


def _load_report(report_id: str) -> dict:
    """按报告 ID 加载 JSON（支持子目录）。"""
    matches = list(qconfig.REPORT_DIR.rglob(f"{report_id}.json"))
    if not matches:
        raise HTTPException(404, f"报告不存在：{report_id}")
    return json.loads(matches[0].read_text(encoding="utf-8"))


@app.on_event("startup")
def _startup() -> None:
    """启动时初始化隔离数据库并刷新 Trace 索引。"""
    qconfig.init_backend_db()
    store.load(force=True).finalize()


@app.get("/api/health")
def health() -> dict:
    """健康检查。"""
    return {"status": "ok", "service": "quality-platform", "port": 8038,
            "traces": len(store.traces), "commit": qconfig.git_sha(True),
            "llm": "OFFLINE", "scada": "MOCK"}


@app.get("/api/traces")
def list_traces(device_no: str = "", fault_code: str = "", work_order_no: str = "",
                trace_id: str = "", status: str = "",
                limit: int = Query(50, ge=1, le=500)) -> dict:
    """Trace 列表：支持按设备/故障码/工单/Trace ID 查询。"""
    store.load().finalize()
    items = store.list_traces(device_no, fault_code, work_order_no, trace_id, status, limit)
    return {"total": len(items), "items": [_trace_brief(i) for i in items]}


@app.get("/api/traces/{trace_id}")
def trace_detail(trace_id: str) -> dict:
    """Trace 详情：完整节点耗时、状态、异常与业务属性。"""
    store.load().finalize()
    item = store.get(trace_id)
    if not item:
        raise HTTPException(404, "Trace 不存在")
    return item


@app.get("/api/metrics")
def metrics(window_minutes: int = Query(0, ge=0, le=10080)) -> dict:
    """监控指标：QPS、成功率、P95、Token、成本、缓存命中、告警。"""
    store.load().finalize()
    data = store.metrics(window_minutes)
    data.update(store.summary_stats())
    return data


@app.get("/api/alerts")
def alerts() -> dict:
    """告警列表。"""
    store.load().finalize()
    items = store.alerts()
    return {"total": len(items), "items": items[:200]}


@app.get("/api/badcases")
def list_badcases(error_type: str = "", severity: str = "", status: str = "") -> dict:
    """Badcase 列表。"""
    items = BadcaseStore().items
    if error_type:
        items = [i for i in items if i["error_type"] == error_type]
    if severity:
        items = [i for i in items if i["severity"] == severity]
    if status:
        items = [i for i in items if i.get("status") == status]
    return {"total": len(items), "items": items}


@app.get("/api/badcases/{badcase_id}")
def badcase_detail(badcase_id: str) -> dict:
    """Badcase 详情。"""
    item = BadcaseStore().by_id(badcase_id)
    if not item:
        raise HTTPException(404, "Badcase 不存在")
    return item


@app.post("/api/badcases")
def create_badcase(payload: dict) -> dict:
    """人工新增 Badcase（必填字段由前端校验）。"""
    store_bc = BadcaseStore()
    item = payload | {"badcase_id": payload.get("badcase_id") or store_bc.next_id(),
                      "status": payload.get("status", "OPEN"),
                      "retest_result": payload.get("retest_result", {})}
    return store_bc.add(item)


@app.post("/api/badcases/{badcase_id}/retest")
def retest_badcase(badcase_id: str) -> dict:
    """用原问题复测并记录结果。"""
    store_bc = BadcaseStore()
    item = store_bc.by_id(badcase_id)
    if not item:
        raise HTTPException(404, "Badcase 不存在")
    result = BadcaseFactory(store_bc, store).retest(item)
    store.load().finalize()
    return store_bc.attach_retest(badcase_id, result)


@app.get("/api/golden")
def list_golden(offset: int = 0, limit: int = Query(50, ge=1, le=500),
                keyword: str = "") -> dict:
    """Golden Set 浏览（分页 + 关键词）。"""
    items = GoldenSet.load().items
    if keyword:
        items = [i for i in items if keyword in i["question"] or keyword in i["test_id"]]
    return {"total": len(items), "offset": offset, "items": items[offset:offset + limit]}


@app.get("/api/golden/stats")
def golden_stats() -> dict:
    """Golden Set 统计与版本信息。"""
    return GoldenSet.load().stats()


@app.get("/api/gate")
def gate(report_id: str = "", status: str = "") -> dict:
    """门禁结果：默认最新，或按报告 ID / 三态状态选择。"""
    if report_id:
        return _load_report(report_id)
    if status:
        for item in _report_index():
            if item["status"] == status:
                return _load_report(item["report_id"])
    report = _latest_report()
    if not report:
        raise HTTPException(404, "暂无门禁报告，请先运行 eval_gate.py")
    return report


@app.get("/api/gate/runs")
def gate_runs() -> dict:
    """门禁历史运行列表。"""
    return {"items": _report_index()}


@app.get("/api/reports")
def reports() -> dict:
    """报告文件列表。"""
    items = [{"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime}
             for p in sorted(qconfig.REPORT_DIR.rglob("*"), reverse=True) if p.is_file()]
    return {"total": len(items), "items": items[:100]}


@app.get("/api/flywheel")
def flywheel() -> dict:
    """数据飞轮闭环报告（存在则返回）。"""
    path = qconfig.FLYWHEEL_DIR / "flywheel_report.json"
    if not path.exists():
        return {"available": False, "message": "尚未运行数据飞轮脚本"}
    data = json.loads(path.read_text(encoding="utf-8"))
    data["available"] = True
    return data


@app.get("/metrics")
def prometheus_metrics() -> PlainTextResponse:
    """Prometheus 文本格式指标（供 Prometheus/Grafana 采集）。"""
    store.load().finalize()
    m = store.metrics()
    mapping = {"quality_traces_total": m["traces"], "quality_qps": m["qps"],
               "quality_success_rate": m["success_rate"], "quality_p95_ms": m["p95_ms"],
               "quality_tokens_in_total": m["tokens_in"],
               "quality_tokens_out_total": m["tokens_out"],
               "quality_cost_yuan_total": m["cost_yuan"],
               "quality_cache_hit_rate": m["cache_hit_rate"],
               "quality_alerts_total": m["alerts"]}
    body = "# HELP quality_traces_total 已采集 Trace 总数\n"
    body += "\n".join(f"{key} {value}" for key, value in mapping.items()) + "\n"
    return PlainTextResponse(body, media_type="text/plain; version=0.0.4")


@app.get("/")
def index() -> FileResponse:
    """dashboard 首页。"""
    return FileResponse(qconfig.DASHBOARD_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(qconfig.DASHBOARD_DIR)), name="static")


def _trace_brief(item: dict) -> dict:
    """Trace 列表用的精简字段。"""
    attrs = item.get("attrs", {})
    return {"trace_id": item["trace_id"], "name": item.get("name"),
            "status": item.get("status"), "start_ms": item.get("start_ms"),
            "duration_ms": item.get("duration_ms"), "span_count": len(item.get("spans", [])),
            "device_no": attrs.get("device_no", ""), "fault_code": attrs.get("fault_code", ""),
            "confidence": attrs.get("confidence"), "route": attrs.get("route", ""),
            "work_order_no": attrs.get("work_order_no", ""),
            "safety_blocked": attrs.get("safety_blocked", False)}


def main() -> None:
    """本地启动入口（等价 python run.py）。"""
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8038)


if __name__ == "__main__":
    main()
