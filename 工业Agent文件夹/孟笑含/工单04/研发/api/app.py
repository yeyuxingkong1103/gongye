# -*- coding: utf-8 -*-
"""任务2/任务4 FastAPI 业务后端：鉴权 → 权限 → 编排 → 审计 → 可观测。

为什么要中间件做审计与 trace
--------------------------
* 审计必须在**每个**接口上生效，靠人工在每个路由里写 `AUDIT.log()` 一定会漏；
* 用 `@app.middleware("http")` 统一生成 `request_id / trace_id`，写入审计与 OTel span，
  路由内部只关心业务。
* 请求体需要审计时（谁提交了什么），中间件中先读出 body 再放回（Starlette 的坑）。
"""
from __future__ import annotations

import json
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..runtime import config as cfg
from ..runtime import env
from ..runtime.audit import AUDIT
from ..runtime.observability import OBS
from ..runtime.tokens import TOKENS
from ..integration.rbac import Principal

PUBLIC_PATHS = ("/health", "/health/deps", "/api/auth/login", "/api/webhooks/eam/workorder-status",
                "/api/meta", "/openapi.json", "/docs")


def create_app() -> FastAPI:
    from .routes import router
    app = FastAPI(title="工业设备故障智能诊断 Agent", version=__import__("src").__version__,
                  docs_url="/docs", openapi_url="/openapi.json")
    app.include_router(router)

    @app.on_event("startup")
    def _warm_one_agent():
        """启动即预热一个诊断 Agent（首个请求不必等待检索/图谱构建）。"""
        try:
            from ..pipeline.service import get_agent
            get_agent()
        except Exception:                     # noqa: BLE001 - 预热失败不影响服务启动
            pass

    @app.middleware("http")
    async def observe_and_audit(request: Request, call_next):
        t0 = time.time()
        request_id = "req-" + str(int(t0 * 1000))[-8:] + "-" + env.RUN_ID[-4:]
        trace_id = OBS.new_trace()
        request.state.request_id = request_id
        request.state.trace_id = trace_id
        body_text = ""
        if request.method in ("POST", "PUT", "PATCH") and \
                request.headers.get("content-length") not in (None, "0"):
            raw = await request.body()
            body_text = raw.decode("utf-8", "ignore")

            async def _receive():
                return {"type": "http.request", "body": raw, "more_body": False}
            request._receive = _receive          # 放回请求体，供路由再次读取

        principal = None
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            v = TOKENS.verify(auth.split(" ", 1)[1].strip())
            if v.get("valid"):
                principal = Principal.from_claims(v["claims"])
                principal.trace_id = trace_id
        request.state.principal = principal

        with OBS.track(trace_id, "http:%s" % request.url.path,
                       operation="http", request_id=request_id) as holder:
            holder["extra"]["method"] = request.method
            try:
                response = await call_next(request)
            except Exception as exc:                     # noqa: BLE001
                holder["status"] = "ERROR:%s" % type(exc).__name__
                response = JSONResponse({"error": "internal_error",
                                         "detail": str(exc)[:200],
                                         "request_id": request_id}, status_code=500)
        latency = (time.time() - t0) * 1000

        path = request.url.path
        if not path.startswith(PUBLIC_PATHS):
            AUDIT.log(actor_id=principal.subject if principal else "anonymous",
                      actor_role=principal.role if principal else "anonymous",
                      site_id=principal.site_id if principal else "unknown",
                      action="%s %s" % (request.method, path),
                      resource=path, system="api", request_id=request_id,
                      trace_id=trace_id, status="OK" if response.status_code < 400 else "ERROR",
                      latency_ms=latency, error_code="" if response.status_code < 400
                      else "HTTP_%s" % response.status_code,
                      detail={"body_keys": sorted(json.loads(body_text).keys())
                              if body_text.startswith("{") else []})
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Trace-Id"] = trace_id
        return response

    return app


app = create_app()
