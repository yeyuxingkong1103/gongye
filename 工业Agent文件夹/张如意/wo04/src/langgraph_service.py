"""LangGraph Agent 服务容器入口（占位实现）。

诚实说明：本机无真实 LangGraph 工作流部署环境；此模块仅为 Compose 中的服务提供
健康检查与降级占位端点，不代表工单03工作流的生产迁移已完成。
"""
from fastapi import FastAPI

app = FastAPI(title="wo04 langgraph placeholder")


@app.get("/health")
def health():
    return {"status": "placeholder", "note": "未接入工单03真实工作流，未实测"}


@app.post("/invoke")
def invoke(payload: dict):
    return {
        "answer": "LangGraph 占位服务：生产环境需接入工单03真实工作流（未实测）",
        "trace": {"module": "wo04", "status": "placeholder"},
        "received_keys": sorted(payload.keys()),
    }
