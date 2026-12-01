# -*- coding: utf-8 -*-
"""统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈。"""
from __future__ import annotations

from typing import Any, Dict, Optional


class WoError(Exception):
    """业务异常基类：携带 HTTP 状态码 + 机器可读错误码 + 上下文。"""

    code = "WO_ERROR"
    http_status = 400

    def __init__(self, message: str, *, code: Optional[str] = None,
                 http_status: Optional[int] = None, details: Optional[Dict] = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if http_status:
            self.http_status = http_status
        self.details = details or {}

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message,
                "details": self.details, "retryable": self.code in RETRYABLE_CODES}


class ValidationError(WoError):
    """统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈；集中维护该职责的数据与行为。"""
    code = "INVALID_ARGUMENT"
    http_status = 422


class WorkOrderBlocked(WoError):
    """诊断不完整/证据缺失/安全校验失败 -> 拒绝建单。"""

    code = "WORKORDER_BLOCKED"
    http_status = 409


class StateTransitionError(WoError):
    """统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈；集中维护该职责的数据与行为。"""
    code = "INVALID_STATE_TRANSITION"
    http_status = 409


class PermissionDenied(WoError):
    """统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈；集中维护该职责的数据与行为。"""
    code = "PERMISSION_DENIED"
    http_status = 403


class ApprovalRequired(WoError):
    """写操作缺少主管审批令牌 -> 一票否决。"""

    code = "APPROVAL_REQUIRED"
    http_status = 428


class UpstreamError(WoError):
    """统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈；集中维护该职责的数据与行为。"""
    code = "UPSTREAM_ERROR"
    http_status = 502


class UpstreamTimeout(UpstreamError):
    """统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈；集中维护该职责的数据与行为。"""
    code = "TIMEOUT"
    http_status = 504


class NotFound(WoError):
    """统一错误码：工具层、权限层、状态层对外返回结构化错误，不抛裸异常堆栈；集中维护该职责的数据与行为。"""
    code = "NOT_FOUND"
    http_status = 404


RETRYABLE_CODES = {"TIMEOUT", "UPSTREAM_ERROR", "RATE_LIMITED"}


def ok(data: Any = None, message: str = "ok") -> Dict[str, Any]:
    return {"code": 0, "message": message, "data": data}


def fail(err: WoError) -> Dict[str, Any]:
    return {"code": err.code, "message": err.message, "data": err.details,
            "retryable": err.code in RETRYABLE_CODES}
