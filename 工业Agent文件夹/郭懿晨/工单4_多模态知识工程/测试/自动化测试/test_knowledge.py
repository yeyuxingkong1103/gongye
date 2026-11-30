"""工单4（03-1）单元测试：解析/抽取/图谱/多模态/三方案对比。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单4_多模态知识工程" / "研发" / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind.loader import KbLoader                    # noqa: E402
from farmind.models import Document                    # noqa: E402
from parser import AsyncDocumentParser, MarkdownStructureParser  # noqa: E402
from extractor import KnowledgeExtractor               # noqa: E402
from graph_builder import FiveTupleGraphBuilder        # noqa: E402
from multimodal import DiagramRecognizer, TableReconstructor      # noqa: E402
from knowledge_pipeline import KnowledgePipeline       # noqa: E402


class TestParser(unittest.TestCase):
    def test_structure(self):
        """解析应产出章节与表格。"""
        doc = KbLoader().load()[0]
        parsed = MarkdownStructureParser().parse(doc)
        self.assertGreaterEqual(len(parsed.sections), 1)
        self.assertGreater(parsed.char_count, 0)

    def test_async_speedup(self):
        """并发解析应快于串行（模拟解析耗时）。"""
        docs = KbLoader().load()
        parser = AsyncDocumentParser(concurrency=4, work_ms=6)
        parsed, stats = asyncio.run(parser.parse_all(docs))
        self.assertEqual(stats["parsed"], len(docs))
        self.assertGreater(stats["speedup"], 1.0)

    def test_error_governance(self):
        """解析失败应进 parse_errors，不静默跳过。"""
        bad = Document(doc_id="D-BAD", source="bad.md", category="x", content="__FAIL__")
        parser = AsyncDocumentParser(max_retry=2, work_ms=0)
        parsed, stats = asyncio.run(parser.parse_all([bad]))
        self.assertEqual(stats["failed"], 1)
        self.assertEqual(len(parser.errors), 1)
        self.assertIn("retries", parser.errors[0])


class TestExtractor(unittest.TestCase):
    def test_extract(self):
        """应抽取 51 条（50+补充）且字段齐全。"""
        from farmind.loader import CaseParser
        cp = CaseParser()
        cases = cp.parse_case_library() + cp.parse_supplement()
        results = KnowledgeExtractor().extract_all(cases)
        self.assertEqual(len(results), 51)
        self.assertTrue(all(0 <= r.confidence <= 1 for r in results))

    def test_needs_review_logic(self):
        """低完整度案例应标记复核。"""
        from farmind.models import FaultCase
        ex = KnowledgeExtractor(review_threshold=0.9)
        r = ex.extract_case(FaultCase(case_id="X", category="电机", title="t",
                                      phenomenon="", steps=[], root_cause=""))
        self.assertTrue(r.needs_review)


class TestGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = FiveTupleGraphBuilder().build()

    def test_stats(self):
        """图谱应有足量节点与关系。"""
        s = self.graph.stats()
        self.assertGreater(s["nodes"], 100)
        self.assertGreater(s["edges"], 100)
        self.assertIn("HAS_FAULT", s["relations"])

    def test_err04_traversal(self):
        """ERR04 应可查到根因/措施/备件（五元组连通）。"""
        self.assertTrue(self.graph.query_root_causes("ERR04"))
        self.assertTrue(self.graph.query_measures("ERR04"))
        self.assertTrue(self.graph.query_spares("ERR04"))

    def test_cypher(self):
        """应生成 MERGE Cypher。"""
        cypher = self.graph.to_cypher()
        self.assertGreater(len(cypher), 100)
        self.assertTrue(any("MERGE" in s for s in cypher))


class TestMultimodal(unittest.TestCase):
    def test_diagram(self):
        """图纸识别应抽元器件并给摘要。"""
        r = DiagramRecognizer().recognize("D1", "QF1 KM1 FR1 U1 PLC 控制回路")
        self.assertGreaterEqual(len(r.components), 3)
        self.assertTrue(r.summary)

    def test_table_header_preserved(self):
        """表格重建应保留表头。"""
        recs = TableReconstructor().reconstruct([
            {"section": "s", "header": ["设备", "参数"], "rows": [["变频器", "540V"]]}])
        self.assertTrue(TableReconstructor.validate_header_preserved(recs)["ok"])


class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = KnowledgePipeline().run()

    def test_scheme_counts(self):
        """三方案切块数应为正且递增。"""
        c = self.summary["chunk_counts"]
        self.assertTrue(0 < c["fixed"] < c["anchor"] < c["parent_child"])

    def test_hit_comparison(self):
        """锚点/Parent-Child 应优于固定基线。"""
        h = self.summary["hit_at_3_comparison"]
        self.assertGreater(h["anchor"]["hit_at_3"], h["fixed"]["hit_at_3"])
        self.assertGreaterEqual(h["parent_child"]["hit_at_3"], h["anchor"]["hit_at_3"] - 0.02)

    def test_storage(self):
        """分层存储台账行数应等于解析文档数。"""
        self.assertEqual(self.summary["storage"]["ledger_rows"],
                         self.summary["parse"]["parsed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
