# -*- coding: utf-8 -*-
"""API 安全：密钥校验、角色鉴权与简单限流。"""

from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

from fastapi import HTTPException, Request

from src.api.container import ServiceContainer


def get_container() -> ServiceContainer:
    return ServiceContainer.get()


def require_role(role: str, allowed: Tuple[str, ...]) -> None:
    """角色鉴权；不允许则返回 403，并附带审计提示。"""
    if role not in allowed:
        raise HTTPException(status_code=403,
                            detail=f"角色 {role} 无权限执行该操作，需 {allowed}")


class RateLimiter:
    """基于滑动窗口的每客户端限流（生产建议替换为网关/Redis 限流）。"""

    def __init__(self, per_minute: int = 120) -> None:
        self.per_minute = per_minute
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.time()
        window = self._hits[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后重试")
        window.append(now)


def verify_api_key(request: Request) -> None:
    """校验 X-API-Key；健康检查/指标/文档端点豁免。"""
    path = request.url.path
    if path in ("/health", "/metrics") or path.startswith(("/docs", "/openapi")):
        return
    expected = os.getenv("IA_API_KEY", "dev-key")
    provided = request.headers.get("X-API-Key", "")
    if provided != expected:
        raise HTTPException(status_code=401, detail="无效的 API Key")
