"""工业设备故障智能诊断与工单管理 Agent。

四层架构：知识工程 → 混合检索 → 诊断 Agent → 工单闭环。
默认全链路可离线运行；SCADA/ERP/EAM/LLM 以 MOCK Provider 仿真并显式标注。
"""
from .config import ROOT, WORKSPACE, RETRIEVAL, AGENT, PROVIDERS
from .agent import DiagnosisAgent, AgentState, Checkpointer
from .retrieval import HybridRetriever
from .workorder import WorkOrderManager
from .tools import mcp_router

__all__ = ["ROOT", "WORKSPACE", "RETRIEVAL", "AGENT", "PROVIDERS",
           "DiagnosisAgent", "AgentState", "Checkpointer",
           "HybridRetriever", "WorkOrderManager", "mcp_router"]
__version__ = "1.0.0"
