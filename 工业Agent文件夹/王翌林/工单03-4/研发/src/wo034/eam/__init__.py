"""EAM 集成：Mock 后端、人员匹配、客户端、HITL 审批、派工服务。"""

from .approval import ApprovalService
from .client import EamClient
from .matching import TechnicianMatcher
from .service import DispatchService

__all__ = ["ApprovalService", "EamClient", "TechnicianMatcher", "DispatchService"]
