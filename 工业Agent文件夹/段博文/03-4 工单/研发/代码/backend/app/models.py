"""
工单03-4 数据模型：标准化工单 Schema、状态机、反馈与审核。
"""
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class WorkOrderStatus(str, Enum):
    """显式工单状态机。"""
    PENDING_CREATE = "待创建"
    PENDING_APPROVAL = "待审批"
    DISPATCHED = "已派工"
    IN_PROGRESS = "维修中"
    PENDING_REVIEW = "待审核"
    CLOSED = "已关闭"
    CANCELLED = "已取消"


TRANSITIONS = {
    WorkOrderStatus.PENDING_CREATE: [WorkOrderStatus.PENDING_APPROVAL, WorkOrderStatus.CANCELLED],
    WorkOrderStatus.PENDING_APPROVAL: [WorkOrderStatus.DISPATCHED, WorkOrderStatus.CANCELLED],
    WorkOrderStatus.DISPATCHED: [WorkOrderStatus.IN_PROGRESS, WorkOrderStatus.CANCELLED],
    WorkOrderStatus.IN_PROGRESS: [WorkOrderStatus.PENDING_REVIEW],
    WorkOrderStatus.PENDING_REVIEW: [WorkOrderStatus.CLOSED, WorkOrderStatus.IN_PROGRESS],
    WorkOrderStatus.CLOSED: [],
    WorkOrderStatus.CANCELLED: [],
}


class SpareItem(BaseModel):
    """备件条目：库存结论必须带来源与时间戳。"""
    part_no: str
    name: str = ""
    quantity: int = 1
    local_stock: Optional[int] = None
    safety_stock: Optional[int] = None
    is_shortage: Optional[bool] = None
    bin_location: Optional[str] = None
    cross_warehouse: List[Dict[str, Any]] = Field(default_factory=list)
    stock_status: str = "PENDING_CHECK"
    stock_data_status: str = "MOCK"
    source: str = ""
    checked_at: Optional[str] = None


class SafetyInfo(BaseModel):
    """安全信息：来自 03-3 的校验结果与 LOTO 步骤。"""
    passed: bool = False
    violations: List[str] = Field(default_factory=list)
    requires_approval: bool = True
    loto_steps: List[str] = Field(default_factory=list)


class DispatchInfo(BaseModel):
    """派工信息：Agent 只给推荐，主管确认后才写 EAM。"""
    required_skill: str = ""
    required_certifications: List[str] = Field(default_factory=list)
    recommended: List[Dict[str, Any]] = Field(default_factory=list)
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    assignee: Optional[str] = None
    assignee_id: Optional[str] = None


class WorkOrder(BaseModel):
    """标准工单（六要素：基本信息、故障诊断、备件、派工、安全、状态）。"""
    workorder_id: str
    workorder_no: str = ""
    source_diagnosis_id: str = ""
    trace_id: str = ""
    # 1) 基本信息
    device_id: str
    device_name: str = ""
    site: str = "East_China"
    site_name: str = ""
    # 2) 故障诊断
    fault_code: str
    fault_type: str
    severity: str = "P2"
    confidence: float = 0.0
    diagnosis_summary: str = ""
    root_causes: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_count: int = 0
    evidence_digest: List[str] = Field(default_factory=list)
    # 3) 备件
    spares: List[SpareItem] = Field(default_factory=list)
    transfer_drafts: List[Dict[str, Any]] = Field(default_factory=list)
    # 4) 派工
    dispatch: DispatchInfo = Field(default_factory=DispatchInfo)
    # 5) 安全
    safety: SafetyInfo = Field(default_factory=SafetyInfo)
    repair_steps: List[Dict[str, Any]] = Field(default_factory=list)
    # 6) 状态与工时
    status: WorkOrderStatus = WorkOrderStatus.PENDING_CREATE
    estimated_hours: float = 2.0
    urgency_level: str = "P2"
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    created_by: str = "03-3 诊断Agent"
    eam_workorder_no: Optional[str] = None
    erp_request_id: Optional[str] = None
    feedback: Dict[str, Any] = Field(default_factory=dict)
    expert_review: Dict[str, Any] = Field(default_factory=dict)
    knowledge_version: Optional[str] = None


class FeedbackRequest(BaseModel):
    """维修结果反馈。"""
    actual_root_cause: str = ""
    actual_steps: List[str] = Field(default_factory=list)
    actual_spares: List[Dict[str, Any]] = Field(default_factory=list)
    actual_hours: float = 0.0
    trial_run_result: str = ""
    photos: List[str] = Field(default_factory=list)
    reports: List[str] = Field(default_factory=list)
    technician_feedback: str = ""


class ExpertReviewRequest(BaseModel):
    """专家审核：通过 / 退回 / 补充 / 驳回。"""
    decision: str = Field(..., description="approve/return/supplement/reject")
    reviewer: str = "李专家"
    comment: str = ""


class DispatchApprovalRequest(BaseModel):
    """维修主管派工审批。"""
    technician_id: str
    reviewer: str = "王主管"
    comment: str = "同意派工"
