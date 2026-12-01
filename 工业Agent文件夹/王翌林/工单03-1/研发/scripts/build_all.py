#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""任务1~5 一键构建：盘点 → 并发解析 → 多模态 → 抽取 → 清洗入库 → 切块 → 向量库 → 图谱。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo031.common.config import CONFIG  # noqa: E402
from wo031.common.utils import json_write, timer  # noqa: E402
from wo031.extract.extractor import KnowledgeExtractor  # noqa: E402
from wo031.extract.repository import KnowledgeRepository  # noqa: E402
from wo031.graph.kg import KnowledgeGraph  # noqa: E402
from wo031.index.chunker import Chunker  # noqa: E402
from wo031.index.evaluator import run_comparison  # noqa: E402
from wo031.index.vector_store import VectorStore, build_vector_store  # noqa: E402
from wo031.ingest.inventory import AssetInventory  # noqa: E402
from wo031.ingest.multimodal import MultimodalPipeline  # noqa: E402
from wo031.ingest.runner import AsyncParseRunner  # noqa: E402


def main() -> dict:
    CONFIG.ensure_dirs()
    error_log = CONFIG.STORE_DIR / "parse_errors.jsonl"
    if error_log.exists():
        error_log.unlink()  # 每次全量构建重新生成异常台账，避免历史噪声
    summary = {"started_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "steps": {}}
    start_all = time.perf_counter()

    with timer() as t:
        manifest = AssetInventory().run()
    summary["steps"]["inventory"] = {"elapsed_ms": t["elapsed_ms"], "doc_count": manifest["doc_count"],
                                     "categories": manifest["category_counts"],
                                     "formats": manifest["format_counts"]}

    with timer() as t:
        parse_perf = AsyncParseRunner().run(manifest)
    summary["steps"]["parse"] = {**{k: parse_perf[k] for k in
                                    ("serial_total_s", "concurrent_total_s", "speedup", "failed")},
                                 "elapsed_ms": t["elapsed_ms"]}

    with timer() as t:
        multimodal = MultimodalPipeline().run()
    summary["steps"]["multimodal"] = {
        "elapsed_ms": t["elapsed_ms"],
        "component_count": multimodal["drawing"]["component_count"],
        "accuracy": multimodal["drawing"]["evaluation"]["accuracy"],
        "review": multimodal["drawing"]["review_queue"],
        "table_rows": multimodal["table"]["row_count"],
        "cross_page_merged": multimodal["table"]["cross_page_merged"],
        "safety_attached": multimodal["table"]["safety_attached"],
    }

    with timer() as t:
        items = KnowledgeExtractor().run()
        knowledge = KnowledgeRepository().persist(items)
    summary["steps"]["knowledge"] = {"elapsed_ms": t["elapsed_ms"], **knowledge}

    chunker = Chunker()
    summary["steps"]["chunks"] = {}
    with timer() as t:
        for strategy in ("fixed", "anchor", "parent_child"):
            chunks = chunker.build(strategy)
            summary["steps"]["chunks"][strategy] = len(chunks)
    summary["steps"]["chunks"]["elapsed_ms"] = t["elapsed_ms"]

    with timer() as t:
        if __import__("os").getenv("WO31_REUSE_VECTORS") == "1":
            index_stats = {s: {"total": VectorStore(s).load().count()}
                           for s in ("fixed", "anchor", "parent_child")}
        else:
            index_stats = {s: build_vector_store(s) for s in ("fixed", "anchor", "parent_child")}
        snapshot = VectorStore("anchor").load().snapshot("v1.0")
    summary["steps"]["vectors"] = {
        "elapsed_ms": t["elapsed_ms"],
        "counts": {s: index_stats[s]["total"] for s in index_stats},
        "snapshot": str(snapshot.relative_to(CONFIG.BASE_DIR)),
    }

    with timer() as t:
        graph = KnowledgeGraph()
        graph_summary = graph.build()
        validation = graph.validate()
        json_write(CONFIG.GRAPH_DIR / "err04_facts.json", graph.fault_facts("ERR04"))
    summary["steps"]["graph"] = {"elapsed_ms": t["elapsed_ms"], **graph_summary,
                                 "validation": {k: validation[k] for k in
                                                ("five_tuple_coverage", "issue_count")}}

    with timer() as t:
        evaluation = run_comparison()
    summary["steps"]["evaluation"] = {"elapsed_ms": t["elapsed_ms"],
                                      "results": {s: {"hit3": r["hit3"], "mrr": r["mrr"]}
                                                  for s, r in evaluation["results"].items()}}

    summary["elapsed_s"] = round(time.perf_counter() - start_all, 2)
    summary["config_version"] = CONFIG.config_version()
    json_write(CONFIG.INDEX_DIR / "build_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    main()
