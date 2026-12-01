# -*- coding: utf-8 -*-
"""领域事件：状态机每次流转、审批、库存查询、知识版本变更均触发事件。

事件同时写入：
1. MySQL event_outbox（可靠出箱，供 04 Webhook 投递）；
2. MongoDB events 集合（可检索审计）；
3. data/traces/events.jsonl（便于 05 Trace 串联）。
"""
from __future__ import annotations

import uuid
from typing import Dict, List, Optional

from .config import CONFIG
from .utils import jsonl_append, now_iso, sha1_text
from .storage.layers import LayeredStore

EVENT_TYPES = {
    "workorder.created": "工单已创建",
    "workorder.submitted": "工单已提交审批",
    "workorder.approved": "主管审批通过",
    "workorder.rejected": "主管审批驳回",
    "workorder.dispatched": "EAM 已派工",
    "workorder.repair_started": "维修开始",
    "workorder.feedback_submitted": "维修反馈已提交",
    "workorder.reviewed": "专家审核完成",
    "workorder.status_changed": "状态变更",
    "workorder.cancelled": "工单已取消",
    "erp.inventory_queried": "ERP 库存已查询",
    "erp.inventory_unknown": "ERP 异常，库存未知",
    "erp.transfer_draft_created": "跨仓调拨草稿已生成",
    "knowledge.version_created": "知识版本已创建",
    "knowledge.rolled_back": "知识已回滚",
    "knowledge.rejected": "知识入库失败入异常队列",
    "tool.invoked": "工具调用",
    "rbac.overreach": "越权尝试",
}


class EventBus:
    """轻量事件总线（出箱模式）。"""

    def __init__(self, store: LayeredStore, trace_path=None) -> None:
        self.store = store
        self.trace_path = trace_path or (CONFIG.TRACE_DIR / "events.jsonl")

    def emit(self, event_type: str, workorder_id: str = "", payload: Optional[Dict] = None,
             actor: str = "system") -> Dict:
        event = {
            "event_id": f"EV-{sha1_text(event_type + workorder_id + uuid.uuid4().hex)[:20]}",
            "event_type": event_type,
            "event_label": EVENT_TYPES.get(event_type, event_type),
            "workorder_id": workorder_id,
            "actor": actor,
            "created_at": now_iso(),
            "payload": payload or {},
        }
        self.store.mysql.emit_event(event)
        self.store.mongo.insert("events", event)
        jsonl_append(self.trace_path, [event])
        return event

    def list(self, workorder_id: str = "", limit: int = 100) -> List[Dict]:
        return self.store.mysql.list_events(workorder_id, limit=limit)

    def replay_file(self, limit: int = 200) -> List[Dict]:
        from ..utils import jsonl_read

        return jsonl_read(self.trace_path, limit=limit)
