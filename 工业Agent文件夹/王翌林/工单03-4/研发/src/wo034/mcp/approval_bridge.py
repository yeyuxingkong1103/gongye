# -*- coding: utf-8 -*-
"""审批桥：MCP 网关与 ApprovalService 解耦，便于单测替换。"""
from __future__ import annotations

from typing import Dict, Optional

from ..common.errors import ApprovalRequired
from ..eam.approval import ApprovalService


class ApprovalBridge:
    """把 ApprovalService 的令牌校验/签发收敛为网关依赖。"""

    def __init__(self, approvals: Optional[ApprovalService] = None) -> None:
        self.approvals = approvals

    def verify(self, token: str, workorder_id: str = "", action: str = "") -> Dict:
        if self.approvals is None:
            raise ApprovalRequired("审批服务未装配")
        return self.approvals.verify_token(token, workorder_id, action)

    def issue(self, approval_id: str) -> Dict:
        if self.approvals is None:
            raise ApprovalRequired("审批服务未装配")
        return self.approvals.issue_token(approval_id)
