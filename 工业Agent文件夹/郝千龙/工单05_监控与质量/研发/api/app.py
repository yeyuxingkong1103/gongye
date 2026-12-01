# -*- coding: utf-8 -*-
"""FastAPI 应用入口。

启动：uvicorn src.api.app:app --host 0.0.0.0 --port 8000
文档：/docs（Swagger UI）、/redoc
"""

from __future__ import annotations

import json
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from src.api.container import ServiceContainer
from src.api.routes_diag import router as diag_router
from src.api.routes_knowledge import router as knowledge_router
from src.api.routes_workorder import router as workorder_router
from src.api.security import RateLimiter, verify_api_key
from src.core.config import get_settings

settings = get_settings()
limiter = RateLimiter(per_minute=int(os.getenv(
    "IA_RATE_LIMIT_PER_MINUTE", settings.get("api.rate_limit_per_minute", 120))))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动预热：加载嵌入模型、索引与图谱，避免首请求超时。"""
    t0 = time.perf_counter()
    container = ServiceContainer.get()
    app.state.warmup_ms = round((time.perf_counter() - t0) * 1000, 2)
    print(f"[startup] 服务预热完成 {app.state.warmup_ms} ms, "
          f"chunks={len(container.agent.retriever.store.order)}")
    yield
    print("[shutdown] 服务已停止")


def create_app() -> FastAPI:
    app = FastAPI(
        title="工业设备故障智能诊断与工单管理 Agent",
        version=settings.get("project.version", "1.0.0"),
        description="知识工程 + 混合检索 + 图谱增强 + 安全门禁 + 工单闭环 + 数据飞轮",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """统一鉴权、限流与耗时统计。"""
        try:
            verify_api_key(request)
            client = request.client.host if request.client else "unknown"
            limiter.check(f"{client}:{request.headers.get('X-API-Key', '')}")
        except HTTPException as exc:
            # 中间件内不能直接抛 HTTPException，必须转成 JSON 响应
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Response-Time-Ms"] = str(round((time.perf_counter() - t0) * 1000, 2))
        return response

    app.include_router(diag_router)
    app.include_router(workorder_router)
    app.include_router(knowledge_router)

    @app.get("/", include_in_schema=False)
    async def root():
        return RedirectResponse("/docs")

    @app.get("/health", summary="健康检查")
    async def health():
        manifest_path = settings.paths["index_dir"] / "manifest.json"
        manifest = {}
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        container = ServiceContainer.get()
        return {
            "status": "ok",
            "version": settings.get("project.version"),
            "chunks": len(container.agent.retriever.store.order),
            "index_backend": container.agent.retriever.store.backend,
            "embedding_backend": container.agent.retriever.embedder.backend,
            "built_at": manifest.get("built_at"),
            "llm_backend": settings.get("agent.llm.backend"),
        }

    @app.get("/metrics", response_class=PlainTextResponse, summary="Prometheus 指标")
    async def metrics():
        s = ServiceContainer.get().stats()
        cache = s["retrieval"]["cache"]
        lines = [
            f"ia_requests_total {s['requests']}",
            f"ia_errors_total {s['errors']}",
            f"ia_qps_avg {s['qps_avg']}",
            f"ia_latency_p50_ms {s['p50_ms']}",
            f"ia_latency_p95_ms {s['p95_ms']}",
            f"ia_cache_hit_rate {cache.get('hit_rate', 0)}",
            f"ia_knowledge_chunks {s['retrieval']['chunks']}",
            f"ia_flywheel_pending {s['flywheel']['pending']}",
            f"ia_uptime_seconds {s['uptime_seconds']}",
        ]
        return "\n".join(lines) + "\n"

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("IA_PORT", "8000")))
