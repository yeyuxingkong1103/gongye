"""工单4（03-1）—— 知识工程流水线编排与三方案 Hit@3 对比。

串联：并发解析 → 知识抽取 → 图谱构建 → 三方案切块（固定/锚点/Parent-Child）
→ 向量入库 → Golden Set 评测 → 分层存储（MySQL/Mongo/Redis 模拟）→ 产物落盘。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (str(ROOT), str(SRC)):
    if str(p) not in sys.path:
        sys.path.insert(0, p)

from farmind.config import get_settings                       # noqa: E402
from farmind.golden import Evaluator, GoldenBuilder           # noqa: E402
from farmind.loader import CaseParser, KbLoader               # noqa: E402
from farmind.store import VectorStore                         # noqa: E402
from farmind.storage import CacheStore, DocumentStore, RelationalStore  # noqa: E402
from farmind.text import AnchorChunker, FixedChunker, ParentChildBuilder  # noqa: E402
from extractor import KnowledgeExtractor                      # noqa: E402
from graph_builder import FiveTupleGraphBuilder               # noqa: E402
from parser import AsyncDocumentParser                        # noqa: E402


class KnowledgePipeline:
    """工业多模态知识工程编排。"""

    def __init__(self) -> None:
        self.cfg = get_settings()
        self.out = self.cfg.output_dir / "工单04"
        self.out.mkdir(parents=True, exist_ok=True)
        self.schemes: Dict[str, list] = {}

    def build_chunks(self) -> Dict[str, int]:
        """构建三方案切块并返回各自数量。"""
        docs = KbLoader().load()
        fixed = []
        for d in docs:
            fixed.extend(FixedChunker().chunk_document(d))
        anchor = AnchorChunker().chunk_all()
        parent_child = ParentChildBuilder().build(anchor)
        self.schemes = {"fixed": fixed, "anchor": anchor, "parent_child": parent_child}
        return {k: len(v) for k, v in self.schemes.items()}

    @staticmethod
    def _pack(name: str, chunk_count: int, report: dict) -> dict:
        """整理单方案评测结果为统一结构。"""
        return {
            "scheme": name, "chunk_count": chunk_count,
            "hit_at_3": report["hit_at_3"], "recall_at_3": report["recall_at_3"],
            "mrr": report["mrr"], "defect_distribution": report["defect_distribution"],
        }

    def evaluate_schemes(self) -> Dict[str, dict]:
        """在同一 Golden Set 上评测三方案。

        固定/锚点：直接对切块检索。
        Parent-Child：Child 精确召回 → 回溯 Parent 补全上下文后再判定命中。
        """
        samples = GoldenBuilder().build_all()
        evaluator = Evaluator(top_k=3)
        results: Dict[str, dict] = {}

        for name in ("fixed", "anchor"):
            store = VectorStore()
            store.upsert(self.schemes[name])
            report = evaluator.evaluate(
                samples, lambda q, k, s=store: [c for c, _ in s.search(q, top_k=k)])
            results[name] = self._pack(name, len(self.schemes[name]), report)

        # Parent-Child：Child 召回 + Parent 补齐
        pc = self.schemes["parent_child"]
        children = [c for c in pc if c.parent_id]
        parents = {c.chunk_id: c for c in pc if c.parent_id is None}
        store = VectorStore()
        store.upsert(children)

        def retrieve_pc(q: str, k: int):
            out, seen = [], set()
            for child, _ in store.search(q, top_k=k * 3):
                unit = parents.get(child.parent_id) or child
                if unit.chunk_id not in seen:
                    seen.add(unit.chunk_id)
                    out.append(unit)
                if len(out) >= k:
                    break
            return out

        report = evaluator.evaluate(samples, retrieve_pc)
        result = self._pack("parent_child", len(pc), report)
        result["retrieval_unit"] = "child_recall->parent_expand"
        results["parent_child"] = result
        return results

    def run(self) -> dict:
        """执行完整流水线并返回汇总。"""
        docs = KbLoader().load()

        # 1) 并发解析
        parser = AsyncDocumentParser(concurrency=4)
        parsed, parse_stats = asyncio.run(parser.parse_all(docs))
        parser.dump_errors(self.out / "parse_errors.jsonl")

        # 2) 知识抽取（含补充 ERR04 案例）
        extractor = KnowledgeExtractor()
        case_parser = CaseParser()
        cases = case_parser.parse_case_library() + case_parser.parse_supplement()
        extractions = extractor.extract_all(cases)
        n_mongo = extractor.write_to_mongo(extractions)

        # 3) 图谱
        graph = FiveTupleGraphBuilder().build()
        cypher = graph.to_cypher()
        (self.out / "graph.cypher").write_text("\n".join(cypher), encoding="utf-8")

        # 4) 三方案切块 + 评测
        chunk_counts = self.build_chunks()
        eval_results = self.evaluate_schemes()

        # 5) 分层存储（模拟 MySQL 台账 / Mongo 解析 / Redis 快照）
        ledger = RelationalStore("assets", pk="doc_id")
        for p in parsed:
            ledger.upsert({"doc_id": p.doc_id, "source": p.source, "chars": p.char_count,
                           "sections": len(p.sections), "tables": len(p.tables)})
        ledger.flush()
        mongo = DocumentStore("parsed")
        for p in parsed:
            mongo.insert(p.to_dict())
        mongo.ensure_index("doc_id")
        mongo.flush()
        cache = CacheStore()
        cache.set("assets:count", len(parsed), ttl=3600)

        summary = {
            "工单": "工单4（03-1）",
            "parse": parse_stats,
            "extraction": {"count": len(extractions), "clean": extractor.clean_stats,
                           "review_queue": len(extractor.review_queue(extractions)),
                           "mongo_docs": n_mongo},
            "graph": graph.stats(),
            "cypher_statements": len(cypher),
            "chunk_counts": chunk_counts,
            "hit_at_3_comparison": eval_results,
            "storage": {"ledger_rows": ledger.count(), "mongo_index": "doc_id",
                        "cache": cache.stats()},
            "graph_queries": {
                "ERR04_root_causes": graph.query_root_causes("ERR04"),
                "ERR04_measures": graph.query_measures("ERR04"),
                "ERR04_spares": graph.query_spares("ERR04"),
            },
        }
        (self.out / "knowledge_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary


if __name__ == "__main__":
    result = KnowledgePipeline().run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
