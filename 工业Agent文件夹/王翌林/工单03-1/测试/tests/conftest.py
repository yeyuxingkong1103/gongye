# -*- coding: utf-8 -*-
"""pytest 公共配置：统一路径、离线哈希向量后端与产物检查。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))
os.environ.setdefault("WO31_EMBED_BACKEND", "hash")  # 单测不依赖 bge 模型，保证快速稳定


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: 需要完整建库产物的集成测试")


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def artifacts():
    """返回已生成的产物路径，并确认建库步骤已执行。"""
    from wo031.common.config import CONFIG

    required = [
        CONFIG.STORE_DIR / "asset_manifest.json",
        CONFIG.INDEX_DIR / "knowledge_items.jsonl",
        CONFIG.INDEX_DIR / "chunks_anchor.jsonl",
        CONFIG.GRAPH_DIR / "graph.cypher",
    ]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        pytest.skip("尚未执行 scripts/build_all.py，缺少产物：" + "；".join(missing))
    return CONFIG
