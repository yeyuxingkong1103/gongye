"""工单模块（工单03-4）：schema + 状态机 + 服务 + 知识沉淀数据飞轮。"""
from industrial_diag.workorder import service, state_machine
from industrial_diag.workorder.schema import ALL_STATUSES, WorkOrder

__all__ = ["WorkOrder", "ALL_STATUSES", "state_machine", "service"]
