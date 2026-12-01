# -*- coding: utf-8 -*-
"""pytest 公共夹具：统一工作目录、模型后端与可复用服务实例。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

os.environ.setdefault("WO32_RERANK_FORCE", "lexical")  # 测试不加载 cross-encoder
os.environ.setdefault("WO32_EMBED_BACKEND", "bge")


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def artifacts() -> Path:
    path = ROOT / "优化" / "data" / "eval"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(scope="session")
def service():
    from wo032.retrieval.service import RAGService

    return RAGService("hybrid")


@pytest.fixture(scope="session")
def graph_service():
    from wo032.retrieval.service import RAGService

    return RAGService("graphrag")
