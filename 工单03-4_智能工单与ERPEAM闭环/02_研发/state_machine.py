#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务3/4 —— 工单显式状态机（六状态主链 + 退回补充辅助态）与事件触发。
每次流转双写 MySQL/MongoDB，产生 StateEvent 供工单04 Webhook 与工单05 Trace 消费。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Callable

from mock_storage import InMemoryMongoDB, InMemoryMySQL, InMemoryRedis

# 扫描件指定六状态：待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭
STATE_LABELS: dict[str, str] = {
    "PENDING_CREATE": "待创建",
    "PENDING_APPROVAL": "待审批",
    "DISPATCHED": "已派工",
    "IN_PROGRESS": "维修中",
    "PENDING_REVIEW": "待审核",
    "CLOSED": "已关闭",
    "RETURNED": "退回补充",  # 专家审核退回辅助态
}


class WorkorderState(str, Enum):
    """工单状态枚举（值为英文 code，与 MySQL 存储一致）。"""
    PENDING_CREATE = "PENDING_CREATE"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    DISPATCHED = "DISPATCHED"
    IN_PROGRESS = "IN_PROGRESS"
    PENDING_REVIEW = "PENDING_REVIEW"
    CLOSED = "CLOSED"
    RETURNED = "RETURNED"


# 显式转移表：任何不在表中的流转一律拒绝，避免状态错乱
TRANSITIONS: dict[str, set[str]] = {
    "PENDING_CREATE": {"PENDING_APPROVAL"},
    "PENDING_APPROVAL": {"DISPATCHED", "RETURNED"},
    "DISPATCHED": {"IN_PROGRESS"},
    "IN_PROGRESS": {"PENDING_REVIEW"},
    "PENDING_REVIEW": {"CLOSED", "RETURNED"},
    "RETURNED": {"IN_PROGRESS"},
    "CLOSED": set(),
}


@dataclass
class StateEvent:
    """状态事件：含 trace_id，供链路追踪与 Webhook 使用。"""
    workorder_id: str
    from_state: str | None
    to_state: str
    operator: str
    event: str
    trace_id: str
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        """序列化事件。"""
        return asdict(self)


class StateMachine:
    """显式状态机：校验合法流转、双写留痕、触发事件监听器。"""

    def __init__(self, mysql: InMemoryMySQL, mongodb: InMemoryMongoDB,
                 redis: InMemoryRedis | None = None) -> None:
        """注入存储；listeners 为事件回调列表（模拟 Webhook/Trace）。"""
        self.mysql = mysql
        self.mongodb = mongodb
        self.redis = redis
        self.listeners: list[Callable[[StateEvent], None]] = []
        self.mongodb.create_index("state_events", "workorder_id")

    def register_listener(self, callback: Callable[[StateEvent], None]) -> None:
        """注册事件监听器，每次合法流转后同步调用。"""
        self.listeners.append(callback)

    def current_state(self, workorder_id: str) -> str | None:
        """读取当前状态：优先 Redis 缓存，回源 MySQL。"""
        if self.redis:
            cached = self.redis.get(f"wo:{workorder_id}")
            if cached:
                return cached
        row = self.mysql.get(workorder_id)
        return row.get("workorder_status") if row else None

    def transition(self, workorder_id: str, to_state: str, operator: str,
                   event: str = "STATE_CHANGED", context: dict[str, Any] | None = None) -> dict[str, Any]:
        """
        执行一次状态流转。
        :param workorder_id: 工单号
        :param to_state: 目标状态 code
        :param operator: 操作人
        :param event: 事件名
        :param context: 附加上下文（如审批结论）
        :return: 统一响应字典
        """
        current = self.current_state(workorder_id)
        if current is None:
            return {"ok": False, "code": "ERR_ILLEGAL_STATE", "message": "工单不存在"}
        if to_state not in TRANSITIONS.get(current, set()):
            return {"ok": False, "code": "ERR_ILLEGAL_STATE",
                    "message": f"非法流转：{STATE_LABELS.get(current, current)} → "
                               f"{STATE_LABELS.get(to_state, to_state)}"}

        # 双写：MySQL 主数据 + Redis 缓存
        self.mysql.update(workorder_id, {"workorder_status": to_state, "_operator": operator})
        if self.redis:
            self.redis.set(f"wo:{workorder_id}", to_state)
        evt = StateEvent(
            workorder_id=workorder_id, from_state=current, to_state=to_state,
            operator=operator, event=event,
            trace_id=f"tr-{int(time.time()*1000)}",
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        )
        doc = evt.to_dict()
        doc["label"] = STATE_LABELS.get(to_state, to_state)
        doc["context"] = context or {}
        self.mongodb.insert("state_events", doc)
        for listener in self.listeners:
            listener(evt)
        return {"ok": True, "code": "OK", "from": current, "to": to_state,
                "label": doc["label"], "event": evt.to_dict()}

    def history(self, workorder_id: str) -> list[dict[str, Any]]:
        """按工单号查询完整状态变更轨迹。"""
        return self.mongodb.find("state_events", workorder_id=workorder_id)

    @staticmethod
    def main_chain() -> list[str]:
        """返回扫描件规定的六状态主链（用于展示与测试）。"""
        return ["PENDING_CREATE", "PENDING_APPROVAL", "DISPATCHED",
                "IN_PROGRESS", "PENDING_REVIEW", "CLOSED"]
