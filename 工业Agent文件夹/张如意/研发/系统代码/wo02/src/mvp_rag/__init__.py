"""工单02 MVP RAG 可执行包（固定切块 + 纯 Dense Top-3 + 简单 Prompt）。

对外只暴露 MVPRAG；不实现黑话增强/混合检索/图谱/结构化 Agent（这些属于工单03）。
"""
from .pipeline import MVPRAG, PRESET_BADCASES  # noqa: F401

__all__ = ["MVPRAG", "PRESET_BADCASES"]
