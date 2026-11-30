"""工单8（04）—— 统一 API 网关与 OpenAI 兼容推理接口。

对外提供 OpenAI 兼容 /v1/chat/completions（供多端与外部集成）、EAM
Webhook（幂等）、审计日志查询。推理走 ModelRouter 的中心/边缘路由，
未接入真实 vLLM 时以 Mock LLM 回填，标记为模拟。
"""

from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fastapi import FastAPI                       # noqa: E402
from pydantic import BaseModel, Field             # noqa: E402
from farmind.llm import LLMClient                 # noqa: E402
from model_router import ModelRouter              # noqa: E402
from ops import AuditLogger, WebhookHandler       # noqa: E402


class GatewayService:
    """网关业务逻辑（供端点与压测复用）。"""

    def __init__(self) -> None:
        self.router = ModelRouter()
        self.llm = LLMClient()
        self.audit = AuditLogger()
        self.webhook = WebhookHandler()

    def handle_chat(self, query: str, complexity: float = 0.5) -> dict:
        """一次对话补全：路由 → 生成 → 审计。返回 OpenAI 兼容结构。"""
        decision = self.router.route(query, complexity)
        answer = self.llm.generate(f"用户问题：{query}", tag="gateway")
        self.audit.log(actor="api", action="chat", target=decision.model,
                       result="ok", payload={"query": query})
        prompt_tokens = self.llm.count_tokens(query)
        completion_tokens = self.llm.count_tokens(answer)
        return {
            "id": "chatcmpl-" + uuid.uuid4().hex[:12],
            "object": "chat.completion",
            "created": int(time.time()),
            "model": decision.model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                      "total_tokens": prompt_tokens + completion_tokens},
            "routing": decision.to_dict(),
        }


app = FastAPI(title="工业诊断 Agent 统一网关", version="1.0.0")
_svc: Optional[GatewayService] = None


class ChatRequest(BaseModel):
    model: str = "auto"
    messages: List[dict] = Field(default_factory=list)
    complexity: float = 0.5


def get_svc() -> GatewayService:
    global _svc
    if _svc is None:
        _svc = GatewayService()
    return _svc


@app.get("/health")
def health() -> dict:
    s = get_svc()
    return {"status": "ok", "models": [r["model"] for r in s.router.rank_models()[:3]]}


@app.post("/v1/chat/completions")
def chat(req: ChatRequest) -> dict:
    """OpenAI 兼容对话补全。"""
    query = ""
    for m in reversed(req.messages):
        if m.get("role") == "user":
            query = m.get("content", "")
            break
    return get_svc().handle_chat(query, req.complexity)


@app.post("/webhook/eam")
def eam_webhook(event: dict) -> dict:
    """EAM 状态变更回调（按 event_id 幂等去重）。"""
    return get_svc().webhook.handle(event)


@app.get("/api/audit/logs")
def audit_logs() -> dict:
    return {"logs": get_svc().audit.logs[-50:]}


@app.get("/api/cost")
def cost() -> dict:
    return get_svc().router.cost_report()
