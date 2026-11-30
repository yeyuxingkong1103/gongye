# -*- coding: utf-8 -*-
"""生产 API 网关（诊断 Agent + 工单闭环统一入口，Docker 部署的主服务）

路由：
  GET /health —— 健康检查（Compose/Nginx 探针）
  POST /api/diagnose —— 故障诊断（LangGraph Agent 全链路）
  POST /api/workorder/create —— 诊断JSON → 标准工单
  POST /api/workorder/dispatch —— 派工（MCP 路由，写操作需审批）
  GET /api/workorder/{wo_id} —— 工单查询（状态+变更日志，全程可追溯）
接口级 Token 认证（生产由 Nginx/网关做 HTTPS + JWT，此处为服务内最低防线）。
"""
import os
import sys
import uuid

from fastapi import FastAPI, HTTPException, Header

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

app = FastAPI(title="Industrial Diagnosis & Workorder Gateway", version="v1.0.0")
API_TOKEN = os.environ.get("GATEWAY_TOKEN", "") # 简单 Token（生产换 JWT/OAuth）


def _auth(token: str):
    """接口认证：网关 Token 校验（未配置则放行——仅限内网联调环境）"""
    if API_TOKEN and token != f"Bearer {API_TOKEN}":
        raise HTTPException(status_code=401, detail="invalid token")


@app.get("/health")
def health():
    """健康探针：核心依赖连通性摘要（不暴露内部细节）"""
    import rgr_hybrid
    try:
        idx = rgr_hybrid.load_index()
        return {"status": "ok", "chunks": idx["meta"]["n_chunks"], "version": "v1.0.0"}
    except Exception as e:
        return {"status": "degraded", "error": str(e)[:100]}


@app.post("/api/diagnose")
def api_diagnose(body: dict, authorization: str = Header(default="")):
    """诊断入口：Query → Agent 全链路 → 六要素 JSON（含 Trace 落盘）"""
    _auth(authorization)
    q = (body or {}).get("query", "").strip()
    if len(q) < 4:
        raise HTTPException(status_code=422, detail="query too short")
    from agn_diagnosis import diagnose
    diag, sid = diagnose(q, device_id=(body or {}).get("device_id"))
    return {"code": 0, "data": {"session_id": sid, "diagnosis": diag}}


@app.post("/api/workorder/create")
def api_wo_create(body: dict, authorization: str = Header(default="")):
    """工单创建：诊断 JSON → 标准工单（幂等；低置信度需 human_approved）"""
    _auth(authorization)
    import wrk_models as W
    diag = (body or {}).get("diagnosis")
    if not diag:
        raise HTTPException(status_code=422, detail="diagnosis required")
    wo = W.build_from_diagnosis(diag, site_id=(body or {}).get("site_id", "East_China"))
    if (body or {}).get("human_approved"):
        wo["human_approved"] = True
    r = W.create(wo)
    return {"code": 0 if r["ok"] else 1, "data": r, "workorder": wo}


@app.post("/api/workorder/dispatch")
def api_wo_dispatch(body: dict, authorization: str = Header(default="")):
    """派工入口：经 MCP 统一路由（写操作强制审批语义，见 mcp_tools_server）"""
    _auth(authorization)
    import mcp_tools_server as MCP
    out = MCP.call("eam_dispatch_workorder", {
        "workorder_id": (body or {}).get("workorder_id", ""),
        "technician_id": (body or {}).get("technician_id", ""),
        "approver": (body or {}).get("approver", "")},
        approval_granted=bool((body or {}).get("approved_by_supervisor")))
    return {"code": 0 if out.get("ok") else 1, "data": out}


@app.get("/api/workorder/{wo_id}")
def api_wo_get(wo_id: str, authorization: str = Header(default="")):
    """工单详情 + 状态变更日志（一票否决#9：全程可追溯）"""
    _auth(authorization)
    import wrk_models as W
    wo = W.get(wo_id)
    if not wo:
        raise HTTPException(status_code=404, detail="workorder not found")
    return {"code": 0, "data": {"workorder": wo, "logs": W.logs(wo_id)}}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8010) # 容器内端口（Nginx 反代 443）
