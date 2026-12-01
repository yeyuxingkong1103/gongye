# -*- coding: utf-8 -*-
"""
应用入口
--------
- 创建 FastAPI 应用、注册路由、挂载前端静态资源。
- 启动时构建/加载知识库（首次约数秒），保证前端打开即有数据。
- 提供 /healthz 供部署探针使用。
"""
from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import get_settings
from app.core.llm_client import get_llm
from app.knowledge.knowledge_base import KnowledgeBase
from app.monitor.trace import get_trace_store

settings = get_settings()
START_TIME = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动阶段准备知识库；关闭阶段无需额外清理（本地存储自动落盘）。"""
    kb = KnowledgeBase.get()
    kb.ensure_ready()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="工业设备故障智能诊断与工单管理 Agent —— 诊断、知识、工单、监控、评测一体化服务",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_credentials=False,
        allow_methods=["*"], allow_headers=["*"],
    )
    app.include_router(router)

    @app.get("/healthz")
    async def healthz() -> Dict[str, Any]:
        return {"status": "ok", "uptime_s": round(time.time() - START_TIME, 1)}

    @app.get("/api/runtime")
    async def runtime() -> Dict[str, Any]:
        kb = KnowledgeBase.get()
        return {"kb_ready": kb.ready, "documents": len(kb.documents),
                "llm": get_llm().health(), "traces": len(get_trace_store().list_traces(500))}

    # 前端静态资源：/ 返回单页应用，其余静态文件由 StaticFiles 提供
    if settings.frontend_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(settings.frontend_dir / "assets"), html=True),
                  name="assets") if (settings.frontend_dir / "assets").exists() else None

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(settings.frontend_dir / "index.html")

        @app.get("/{path:path}")
        async def spa(path: str) -> FileResponse:
            target = settings.frontend_dir / path
            if target.exists() and target.is_file():
                return FileResponse(target)
            return FileResponse(settings.frontend_dir / "index.html")

    return app


app = create_app()
