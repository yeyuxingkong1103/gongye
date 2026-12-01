# -*- coding: utf-8 -*-
"""运行时装配：按依赖顺序构建存储、工单、ERP、EAM、反馈、知识、MCP。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

from ..common.config import CONFIG
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore, build_store
from ..eam.approval import ApprovalService
from ..eam.service import DispatchService
from ..erp.client import ErpClient
from ..erp.mock_backend import ErpMockBackend
from ..erp.spare_tool import SpareInventoryTool
from ..feedback.service import FeedbackService
from ..knowledge.pipeline import KnowledgePipeline
from ..mcp.approval_bridge import ApprovalBridge
from ..mcp.executor import ToolExecutor
from ..mcp.registry import MCPRegistry
from ..mcp.router import ToolRouter
from ..workorder.service import WorkOrderService

SUPERVISOR = Actor("S-9001", "维修主管-陈", "supervisor", "华东")
TECHNICIAN = Actor("T-1003", "王工", "technician", "华东", ["高压电工证", "高处作业证"])
EXPERT = Actor("E-8001", "专家-李", "expert", "华东")
ADMIN = Actor("A-0001", "系统管理员", "admin", "", all_sites=True)


class Runtime:
    """一次进程内的完整业务装配（测试可注入临时存储）。"""

    def __init__(self, store: Optional[LayeredStore] = None,
                 base_dir: Optional[Path] = None, erp_mode: str = "none",
                 erp_fail_times: int = 0, erp_latency_ms: Optional[int] = None) -> None:
        self.store = store or build_store(base_dir)
        self.base_dir = Path(base_dir) if base_dir else CONFIG.BASE_DIR
        self.events = EventBus(self.store)
        self.rbac = RBAC()
        self.workorders = WorkOrderService(self.store, self.events, self.rbac)
        self.erp_backend = ErpMockBackend(latency_ms=erp_latency_ms, error_mode=erp_mode,
                                          fail_times=erp_fail_times)
        self.erp_client = ErpClient(backend=self.erp_backend, cache=self.store.redis)
        self.erp_tool = SpareInventoryTool(self.erp_client, self.store, self.events)
        self.dispatch = DispatchService(self.store, self.workorders, self.erp_tool,
                                        self.events, self.rbac)
        self.feedback = FeedbackService(self.store, self.workorders, self.events, self.rbac)
        self.knowledge = KnowledgePipeline(
            self.store, self.workorders, self.events, self.rbac,
            base_dir=(self.base_dir / "knowledge_runtime") if base_dir else None)
        self.approvals: ApprovalService = self.dispatch.approvals
        self.executor = ToolExecutor(self.store, self.workorders, self.erp_tool,
                                     self.dispatch, self.knowledge)
        self.registry = MCPRegistry(executor=self.executor,
                                    approvals=ApprovalBridge(self.approvals),
                                    store=self.store)
        self.router = ToolRouter(self.registry)

    def actors(self) -> Dict[str, Actor]:
        return {"supervisor": SUPERVISOR, "technician": TECHNICIAN,
                "expert": EXPERT, "admin": ADMIN}

    def snapshot(self) -> Dict:
        return {
            "storage": self.store.meta(),
            "workorders": self.workorders.metrics(),
            "erp": self.erp_tool.stats(),
            "dispatch": self.dispatch.metrics(),
            "feedback": self.feedback.stats(),
            "knowledge": self.knowledge.stats(),
            "mcp": {**self.registry.stats(), "tools": self.registry.list_tools()},
            "rbac": self.rbac.permissions(),
        }
