# -*- coding: utf-8 -*-
"""应用上下文：懒加载检索器/图谱/诊断引擎/业务闭环（进程内单例）。"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Optional

from .common.config import CONFIG
from .diagnosis.engine import DiagnosisEngine
from .graph.kg import KnowledgeGraph
from .retrieval.hybrid import HybridRetriever
from .workorder.flow import EndToEndFlow

_LOCK = threading.Lock()
_CTX: Optional["AppContext"] = None


@dataclass
class AppContext:
    retriever: HybridRetriever
    graph: KnowledgeGraph
    engine: DiagnosisEngine
    flow: EndToEndFlow


def build_context(strategy: str = "anchor") -> AppContext:
    CONFIG.ensure_dirs()
    graph = KnowledgeGraph().load()
    retriever = HybridRetriever(strategy=strategy)
    engine = DiagnosisEngine(retriever, graph)
    flow = EndToEndFlow(engine)
    ctx = AppContext(retriever=retriever, graph=graph, engine=engine, flow=flow)
    return ctx


def get_context() -> AppContext:
    global _CTX
    if _CTX is None:
        with _LOCK:
            if _CTX is None:
                _CTX = build_context()
    return _CTX
