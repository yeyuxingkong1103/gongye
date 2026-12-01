"""
工单03-3 工业设备故障智能诊断Agent —— FastAPI 应用入口。

启动方式：
    python run.py
或：
    uvicorn app.main:app --host 127.0.0.1 --port 8023
浏览器访问 http://127.0.0.1:8023/ 打开诊断平台。
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.routes.diagnosis import router

app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, description="工业设备故障智能诊断 Agent")

# 允许本地前端 / 03-4 跨域调用
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)

# 前端静态资源：研发/代码/frontend
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if (FRONTEND_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="assets")

    @app.get("/")
    def index():
        """返回诊断平台单页。"""
        return FileResponse(str(FRONTEND_DIR / "index.html"))
