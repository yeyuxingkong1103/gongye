"""farmind —— 工业设备故障智能诊断与工单管理 Agent 共享核心库。

本包把跨工单复用的能力（配置、数据模型、向量化、分块、向量库、
BM25、LLM 客户端、Trace、存储适配）收敛到一处，供工单 1~9 的
研发代码统一引用，避免重复实现。

设计原则：
1. 纯本地可运行：默认使用确定性哈希向量与模板化 LLM，无需联网或
   下载大模型即可跑通全链路与单元测试；接入真实模型时通过环境变量切换。
2. 面向对象：每个能力以 class 封装，接口稳定、职责单一。
3. 每个文件 <= 300 行，便于阅读与维护。
"""

from .config import Settings, get_settings
from .models import (
    Chunk, Document, Evidence, FaultCase, ScadaReading,
    DiagnosisResult, WorkOrder, FaultLevel, WorkOrderStatus,
)

__all__ = [
    "Settings", "get_settings",
    "Chunk", "Document", "Evidence", "FaultCase", "ScadaReading",
    "DiagnosisResult", "WorkOrder", "FaultLevel", "WorkOrderStatus",
]
__version__ = "1.0.0"
