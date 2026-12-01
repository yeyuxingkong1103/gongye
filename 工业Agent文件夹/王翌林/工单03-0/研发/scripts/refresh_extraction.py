#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""仅刷新知识抽取结果（不重建向量）：用于补充 needs_review 队列与实体元数据。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from indus_agent.knowledge.extractor import KnowledgeExtractor  # noqa: E402
from indus_agent.knowledge.inventory import AssetInventory  # noqa: E402

if __name__ == "__main__":
    AssetInventory().run()
    items = KnowledgeExtractor().run()
    print("items", len(items), "needs_review", sum(1 for i in items if i.needs_review))
