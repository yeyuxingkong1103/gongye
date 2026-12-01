"""FastAPI 应用装配：中间件、路由、静态多端页面、启动预热。"""
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.agent.pipeline import get_pipeline
from app.knowledge.kb_loader import warm_up
from app.observability import metrics
from app.observability.audit import AuditService
from app.routes import (admin_routes, auth_routes, business_routes, chat_routes,
                        meta_routes, trace_routes)
from app.security.auth import decode_token
from app.services.seed import seed_all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("industrial-agent")

AUDIT_HTTP = os.getenv("AUDIT_HTTP", "1") == "1"
SKIP_AUDIT = ("/health", "/metrics", "/docs", "/openapi", "/console", "/favicon")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动：建表 → 种子数据 → 知识索引预热 → 流水线单例。"""
    from app import database
    database.init_db()
    counts = seed_all()
    stats = warm_up()
    get_pipeline()
    logger.info("服务启动完成：数据=%s，知识=%s", counts, stats.get("vector"))
    yield
    logger.info("服务已停止")


app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"], expose_headers=["X-Process-Time", "X-Trace-Id"])


@app.middleware("http")
async def observe(request: Request, call_next):
    """统一记录耗时、指标与全量接口审计（谁/何时/什么/结果）。"""
    started = time.time()
    metrics.update_active(1)
    response = await call_next(request)
    elapsed = time.time() - started
    path = request.url.path
    metrics.update_active(-1)
    metrics.observe_request(path, request.method, response.status_code, elapsed)
    response.headers["X-Process-Time"] = f"{elapsed * 1000:.1f}ms"
    if AUDIT_HTTP and path.startswith("/api/") and not path.startswith(SKIP_AUDIT):
        claims = {}
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            try:
                claims = decode_token(auth.split(" ", 1)[1])
            except Exception:
                claims = {}
        AuditService.log(claims.get("sub", "anonymous"), claims.get("role", "-"),
                         claims.get("base", "-"), "HTTP", request.method, path,
                         response.status_code, {"query": str(request.query_params)[:200]})
    return response


app.include_router(meta_routes.router)
app.include_router(auth_routes.router)
app.include_router(chat_routes.router)
app.include_router(business_routes.router)
app.include_router(admin_routes.router)
app.include_router(trace_routes.router)


@app.get("/", include_in_schema=False)
def root():
    """根路径跳转到多端控制台。"""
    return RedirectResponse(url="/console/")


if config.FRONTEND_DIR.exists():
    app.mount("/console", StaticFiles(directory=str(config.FRONTEND_DIR), html=True), name="console")
