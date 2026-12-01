# -*- coding: utf-8 -*-
"""知识工程主流水线：盘点 → 解析 → 识别 → 抽取 → 分块 → 向量库/图谱 → 质量校验。"""
import asyncio
import csv
import shutil
import time
from pathlib import Path
from typing import Dict, List

from . import config
from .chunking import AnchorChunker, FixedChunker, ParentChildChunker
from .embedding import EmbedderRegistry
from .eval import GoldenSetBuilder, RetrieverEvaluator
from .extract import KnowledgeExtractor
from .graph import CypherGenerator, GraphBuilder, LocalGraph
from .inventory import AssetInventory
from .models import ReviewItem
from .parsers import ParseRunner
from .quality import QualityAuditor, ReviewService
from .store import AssetLedgerStore, DocumentStore
from .utils import append_jsonl, now_ms, write_json
from .vector_store import LocalVectorStore
from .vision.drawing_parser import DrawingParser


class KnowledgePipeline:
    """端到端编排器，所有中间产物落盘到 `data/`，可单独复查。"""

    def __init__(self) -> None:
        config.ensure_dirs()
        self.inventory = AssetInventory()
        self.embedder = EmbedderRegistry.get()

    def run(self) -> Dict:
        """执行全流程并返回汇总指标。"""
        started = time.time()
        records = self.inventory.scan()
        inv_stats = self.inventory.statistics(records)
        write_json(config.QUALITY_DIR / "asset_inventory.json",
                   {"statistics": inv_stats, "assets": [r.to_dict() for r in records]})

        # 1) 串行 vs 并发基准（3 轮取中位数）
        runner = ParseRunner()
        pa, docs, async_sec = asyncio.run(runner.run(records, config.PARSE_CONCURRENCY))
        timing = runner.timing_report(async_sec)
        bench = runner.benchmark(records, rounds=3, concurrency=4)
        timing.update(bench)
        write_json(config.QUALITY_DIR / "parse_timing.json", timing)
        self._save_assets(pa)
        self._save_parsed(docs)

        # 3) 图纸多模态识别
        drawings = self._recognize_drawings(records)
        write_json(config.PARSED_DIR / "drawings.json", drawings)

        # 4) 知识抽取
        extractor = KnowledgeExtractor()
        items, review = extractor.run(docs)
        review += self._asset_reviews(drawings, docs)
        with open(config.QUALITY_DIR / "knowledge_items.jsonl", "w", encoding="utf-8") as f:
            for item in items:
                f.write(__import__("json").dumps(item.to_dict(), ensure_ascii=False) + "\n")
        write_json(config.QUALITY_DIR / "review_queue.json", [r.to_dict() for r in review])
        write_json(config.QUALITY_DIR / "review_decisions.json",
                   ReviewService().finalize(review, drawings, docs))
        extractor.cleaner.save_report(config.QUALITY_DIR / "cleaning_before_after.csv")

        # 5) 三套切块方案
        chunk_sets = {
            "fixed": FixedChunker().chunk(docs, items, drawings),
            "anchor": AnchorChunker().chunk(docs, items, drawings),
        }
        pc = ParentChildChunker()
        chunk_sets["parent_child"] = pc.chunk(docs, items, drawings)
        parent_chunks = pc.parents()
        write_json(config.QUALITY_DIR / "parent_chunks.json", [c.to_dict() for c in parent_chunks])

        # 6) 向量库 + 评测（同一 Golden Set）
        golden = GoldenSetBuilder().build(items, drawings)
        write_json(config.QUALITY_DIR / "golden_set.json", golden)
        evaluations, idempotent = self._build_and_eval(chunk_sets, golden, parent_chunks)

        # 7) 图谱
        builder = GraphBuilder()
        nodes, edges = builder.build(items, drawings)
        graph_stats = builder.stats()
        graph = LocalGraph(nodes, edges)
        graph.save(config.GRAPH_DIR / "graph.json")
        cypher_info = CypherGenerator().export(nodes, edges, config.GRAPH_DIR / "graph.cypher")
        write_json(config.GRAPH_DIR / "graph_stats.json", {**graph_stats, **cypher_info,
                                                          "sample_query": "电机启动跳闸的根因和备件"})
        write_json(config.GRAPH_DIR / "sample_paths.json", graph.fault_paths(["电机", "QF1", "ERR04"]))

        # 8) 质量校验与清单
        report = QualityAuditor().run(
            [a.to_dict() for a in pa], docs, items,
            pc.parents(), drawings, review,
            self._table_info(docs),
        )
        report["async_speedup"] = timing["speedup"]
        report["idempotent_write"] = idempotent
        report["graph"] = graph_stats
        report["chunk_counts"] = {k: len(v) for k, v in chunk_sets.items()}
        write_json(config.QUALITY_DIR / "quality_report.json", report)
        manifest = self._manifest(records, items, chunk_sets, evaluations, graph_stats)
        write_json(config.QUALITY_DIR / "manifest.json", manifest)

        summary = {
            "assets": inv_stats, "parse": timing, "items": self._item_stats(items),
            "chunks": report["chunk_counts"], "hit3": {k: v["hit_rate"] for k, v in evaluations.items()},
            "graph": graph_stats, "quality_passed": report["passed"],
            "elapsed_sec": round(time.time() - started, 2),
        }
        write_json(config.QUALITY_DIR / "run_summary.json", summary)
        return summary

    def _save_assets(self, assets) -> None:
        """资产台账写库（MySQL / SQLite）。"""
        store = AssetLedgerStore()
        for asset in assets:
            store.upsert(asset.to_dict())

    def _save_parsed(self, docs) -> None:
        """解析产物分层落盘：JSON 文档、Markdown 还原、表格 CSV、图片切片。"""
        (config.PARSED_DIR / "documents").mkdir(parents=True, exist_ok=True)
        (config.PARSED_DIR / "tables").mkdir(parents=True, exist_ok=True)
        (config.PARSED_DIR / "image_slices").mkdir(parents=True, exist_ok=True)
        doc_store = DocumentStore()
        for doc in docs:
            doc_store.save(doc.to_dict())
            write_json(config.PARSED_DIR / "documents" / f"{doc.doc_id}.json", doc.to_dict())
            table_idx = 0
            for block in doc.blocks:
                if block.block_type == "table" and block.table:
                    table_idx += 1
                    path = config.PARSED_DIR / "tables" / f"{doc.doc_id}_T{table_idx}.csv"
                    with open(path, "w", encoding="utf-8-sig", newline="") as f:
                        csv.writer(f).writerows(block.table)
        for png in (config.SOURCE_DIR / "drawings").glob("*.png"):
            shutil.copy2(png, config.PARSED_DIR / "image_slices" / png.name)

    @staticmethod
    def _recognize_drawings(records) -> List[Dict]:
        """对 drawings 目录下的矢量 PDF 做元器件识别。"""
        results = []
        parser = DrawingParser()
        for asset in records:
            if asset.rel_path.startswith("drawings/") and asset.rel_path.endswith(".pdf"):
                result = parser.recognize(config.SOURCE_DIR / asset.rel_path)
                result["doc_id"] = f"DOC-{asset.asset_id[3:]}"
                result["asset_id"] = asset.asset_id
                result["entity_id"] = ""
                results.append(result)
        return results

    @staticmethod
    def _asset_reviews(drawings, docs) -> List[ReviewItem]:
        """把图纸低置信度与图片 OCR 低置信度补进复核队列。"""
        queue = []
        for drawing in drawings:
            if drawing.get("needs_review"):
                queue.append(ReviewItem(item_id=drawing["drawing_id"], item_type="drawing",
                                        reason="图纸识别置信度低于 0.8",
                                        payload={"title": drawing["title"]},
                                        confidence=drawing["confidence"]))
        for doc in docs:
            for block in doc.blocks:
                if block.block_type == "image" and block.meta.get("needs_review"):
                    queue.append(ReviewItem(item_id=block.block_id, item_type="ocr",
                                            reason="OCR 低置信度行占比过高",
                                            payload={"doc": doc.title}, confidence=0.55))
        return queue

    def _build_and_eval(self, chunk_sets, golden, pc_parents) -> tuple:
        """逐方案构建向量库、做幂等校验并评测 Hit@3。"""
        evaluations, idempotent = {}, {}
        parent_map = {c.chunk_id: c for c in pc_parents}
        for name, chunks in chunk_sets.items():
            store = LocalVectorStore(self.embedder)
            first = store.build(chunks, config.CHUNK_VERSION)
            second = store.build(chunks, config.CHUNK_VERSION)   # 幂等：第二次应为 0
            idempotent[name] = {"first_write": first, "second_write": second,
                                "idempotent": second == 0}
            store.snapshot(config.INDEX_DIR / name, config.CHUNK_VERSION)
            evaluator = RetrieverEvaluator(
                store, k=3, parent_map=parent_map if name == "parent_child" else None)
            evaluations[name] = evaluator.run(golden, name)
        write_json(config.QUALITY_DIR / "hit3_compare.json", {
            "embedding": EmbedderRegistry.info(),
            "results": {k: {kk: vv for kk, vv in v.items() if kk != "details"}
                        for k, v in evaluations.items()},
            "details": {k: v["details"] for k, v in evaluations.items()},
        })
        return evaluations, idempotent

    @staticmethod
    def _table_info(docs) -> List[Dict]:
        """汇总表格解析信息，用于跨页表头质量检查。"""
        info = []
        for doc in docs:
            for block in doc.blocks:
                if block.block_type == "table" and block.table:
                    info.append({"doc_id": doc.doc_id, "rows": len(block.table),
                                 "cross_page": block.meta.get("cross_page", False),
                                 "merged_pages": block.meta.get("merged_pages", [])})
        return info

    @staticmethod
    def _item_stats(items) -> Dict:
        """知识条目按类型统计。"""
        stats = {}
        for item in items:
            stats[item.item_type] = stats.get(item.item_type, 0) + 1
        return {"total": len(items), "by_type": stats,
                "avg_confidence": round(sum(i.confidence for i in items) / max(len(items), 1), 3),
                "needs_review": sum(1 for i in items if i.needs_review)}

    @staticmethod
    def _manifest(records, items, chunk_sets, evaluations, graph_stats) -> Dict:
        """版本清单：资产哈希、条目数、切块版本、评测结果与 Tag。"""
        return {
            "tag": "v0.1-03-1",
            "repo_commit": config.REPO_VERSION,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "asset_count": len(records),
            "assets": [{"asset_id": r.asset_id, "rel_path": r.rel_path,
                        "source_hash": r.source_hash} for r in records],
            "knowledge_items": len(items),
            "chunk_version": config.CHUNK_VERSION,
            "chunk_counts": {k: len(v) for k, v in chunk_sets.items()},
            "embedding": EmbedderRegistry.info(),
            "hit3": {k: v["hit_rate"] for k, v in evaluations.items()},
            "graph": graph_stats,
            "rollback": "data/index 下每个方案目录即一份快照，可按目录整体回滚",
        }
