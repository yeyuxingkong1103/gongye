"""工单04 API 请求/响应模型（Pydantic v2）。"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    """登录请求：演示环境使用预置账号。"""
    username: str = Field(..., min_length=2, max_length=32)
    password: str = Field(..., min_length=4, max_length=64)


class RefreshRequest(BaseModel):
    """刷新令牌请求。"""
    refresh_token: str


class RevokeRequest(BaseModel):
    """吊销令牌请求（按 jti 精确吊销）。"""
    jti: str
    reason: str = "主动吊销"


class DiagnoseRequest(BaseModel):
    """故障诊断请求：一句话 + 可选的设备号/基地。"""
    text: str = Field(..., min_length=1, max_length=2000)
    device_no: Optional[str] = None
    session_id: Optional[str] = None
    create_workorder: bool = False
    scada_mode: Optional[str] = None   # live/mock/fault，仅用于联调与降级演练


class WorkOrderCreate(BaseModel):
    """手工创建工单（多端补录）。"""
    device_no: str
    fault_code: str = "UNKNOWN"
    fault_class: str = "未分类"
    priority: str = "P2"
    description: str = ""
    trace_id: str = ""
    safety_notice: str = ""


class WorkOrderEvent(BaseModel):
    """EAM 状态回调事件：event_id 用于幂等去重。"""
    event_id: str
    work_order_no: str
    event_type: str = "STATUS_CHANGED"
    status: Optional[str] = None
    note: str = ""
    occurred_at: Optional[str] = None


class ReviewRequest(BaseModel):
    """专家远程审核。"""
    work_order_no: str
    decision: str = Field(..., pattern="^(approve|reject|need_more_info)$")
    comment: str = ""


class FeedbackRequest(BaseModel):
    """维修结果回填。"""
    work_order_no: str
    result: str
    actual_hours: Optional[float] = None
    replaced_parts: List[str] = []
    note: str = ""


class ChatResponse(BaseModel):
    """诊断响应：六字段结构化输出 + 证据 + Trace + 成本。"""
    code: int = 200
    message: str = "success"
    data: Dict[str, Any] = {}


class Pagination(BaseModel):
    """列表分页参数。"""
    limit: int = Field(50, ge=1, le=300)
    offset: int = Field(0, ge=0)
