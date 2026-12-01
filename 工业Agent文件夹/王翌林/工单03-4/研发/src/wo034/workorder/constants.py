# -*- coding: utf-8 -*-
"""工单状态与业务常量（状态机唯一事实来源）。"""
from __future__ import annotations

STATUS_CREATED = "待创建"
STATUS_PENDING_APPROVAL = "待审批"
STATUS_DISPATCHED = "已派工"
STATUS_IN_REPAIR = "维修中"
STATUS_PENDING_REVIEW = "待审核"
STATUS_CLOSED = "已关闭"
STATUS_RETURNED = "已退回"
STATUS_CANCELLED = "已取消"

ALL_STATUSES = [STATUS_CREATED, STATUS_PENDING_APPROVAL, STATUS_DISPATCHED,
                STATUS_IN_REPAIR, STATUS_PENDING_REVIEW, STATUS_CLOSED,
                STATUS_RETURNED, STATUS_CANCELLED]
TERMINAL_STATUSES = {STATUS_CLOSED, STATUS_CANCELLED}

# 状态机：{当前状态: {动作: 目标状态}}
TRANSITIONS = {
    STATUS_CREATED: {"submit": STATUS_PENDING_APPROVAL, "cancel": STATUS_CANCELLED},
    STATUS_PENDING_APPROVAL: {"approve": STATUS_DISPATCHED, "reject": STATUS_RETURNED,
                              "cancel": STATUS_CANCELLED},
    STATUS_DISPATCHED: {"start": STATUS_IN_REPAIR, "cancel": STATUS_CANCELLED},
    STATUS_IN_REPAIR: {"submit_feedback": STATUS_PENDING_REVIEW, "cancel": STATUS_CANCELLED},
    STATUS_PENDING_REVIEW: {"close": STATUS_CLOSED, "reject": STATUS_RETURNED,
                            "cancel": STATUS_CANCELLED},
    STATUS_RETURNED: {"submit": STATUS_PENDING_APPROVAL, "rework": STATUS_IN_REPAIR,
                      "cancel": STATUS_CANCELLED},
    STATUS_CLOSED: {},
    STATUS_CANCELLED: {},
}

# 动作 -> 所需权限
ACTION_PERMISSION = {
    "submit": "workorder.create",
    "cancel": "workorder.cancel",
    "approve": "workorder.dispatch",
    "reject": ("workorder.dispatch", "workorder.review"),
    "start": "workorder.feedback",
    "submit_feedback": "workorder.feedback",
    "close": "workorder.review",
    "rework": "workorder.feedback",
}

# 动作 -> 事件类型
ACTION_EVENT = {
    "submit": "workorder.submitted",
    "cancel": "workorder.cancelled",
    "approve": "workorder.approved",
    "reject": "workorder.rejected",
    "start": "workorder.repair_started",
    "submit_feedback": "workorder.feedback_submitted",
    "close": "workorder.reviewed",
    "rework": "workorder.returned",
}

URGENCY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
