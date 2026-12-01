#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一键构建：资产盘点 → 知识抽取 → 三策略切块 → 知识图谱 → 图纸识别 → 向量库。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from indus_agent.common.config import CONFIG  # noqa: E402
from indus_agent.common.storage import json_write  # noqa: E402
from indus_agent.graph.kg import KnowledgeGraph  # noqa: E402
from indus_agent.knowledge.chunker import Chunker  # noqa: E402
from indus_agent.knowledge.drawing import run_drawing_recognition  # noqa: E402
from indus_agent.knowledge.extractor import KnowledgeExtractor  # noqa: E402
from indus_agent.knowledge.indexer import build_index_for  # noqa: E402
from indus_agent.knowledge.inventory import AssetInventory  # noqa: E402


def main(strategies=("fixed", "anchor", "parent_child")) -> None:
    CONFIG.ensure_dirs()
    summary = {}
    t0 = time.perf_counter()

    inv = AssetInventory()
    manifest = inv.run()
    summary["assets"] = {"count": manifest["doc_count"], "categories": manifest["category_counts"]
                         if "category_counts" in manifest else manifest["categories"],
                         "commit": manifest["commit_sha"]}

    items = KnowledgeExtractor().run()
    summary["items"] = {"count": len(items),
                        "cases": sum(1 for i in items if i.doc_type == "fault_case"),
                        "needs_review": sum(1 for i in items if i.needs_review)}
    item_dicts = [i.to_dict() for i in items]

    chunker = Chunker()
    summary["chunks"] = {}
    for s in strategies:
        chunks = chunker.build(s)
        summary["chunks"][s] = len(chunks)

    # 知识图谱
    erp = json.loads((CONFIG.INTEGRATION_DIR / "erp_spare_mock.json").read_text(encoding="utf-8"))
    extra = json.loads((CONFIG.DATA_DIR / "integration" / "erp_overrides.json").read_text(encoding="utf-8"))
    scada = json.loads((CONFIG.INTEGRATION_DIR / "scada_points.json").read_text(encoding="utf-8"))
    graph = KnowledgeGraph()
    graph_summary = graph.build(item_dicts, erp["items"] + extra["items"], scada)
    graph.save()
    summary["graph"] = graph_summary
    summary["graph_eval"] = graph.evaluate()

    # 图纸识别
    svg = CONFIG.RAW_DIR / "drawings" / "port_crane_main_hoist.svg"
    gt = CONFIG.TEST_DATA_DIR / "drawing_label.json"
    if svg.exists() and gt.exists():
        draw = run_drawing_recognition(svg, gt, CONFIG.INDEX_DIR / "drawing_result.json")
        summary["drawing"] = draw["evaluation"]

    # 向量库（三种策略各建一份，供 Hit@3 对照）
    summary["index"] = {}
    for s in strategies:
        summary["index"][s] = build_index_for(s)

    summary["elapsed_s"] = round(time.perf_counter() - t0, 2)
    json_write(CONFIG.STORE_DIR / "storage_meta.json", {
        "mysql": "sqlite-fallback", "mongodb": "file-docstore", "redis": "ttl-memory-cache",
        "qdrant": "qdrant-client-memory+npz", "neo4j": "networkx+cypher-export",
        "scada": CONFIG.SCADA_MODE, "data_note": "降级事实在此显式标注，不伪装为真实服务",
    })
    json_write(CONFIG.INDEX_DIR / "build_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
