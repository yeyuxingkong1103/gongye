# -*- coding: utf-8 -*-
"""单元测试（PyUnit）：覆盖解析、识别、抽取、切块、幂等与评测口径。"""
import asyncio
import unittest
from pathlib import Path

from kb_engine import config
from kb_engine.chunking import AnchorChunker, FixedChunker, ParentChildChunker
from kb_engine.extract import KnowledgeExtractor
from kb_engine.inventory import AssetInventory
from kb_engine.models import AssetRecord
from kb_engine.parsers import ParseRunner
from kb_engine.parsers.markdown_parser import MarkdownParser
from kb_engine.parsers.pdf_parser import PDFParser
from kb_engine.utils import read_json
from kb_engine.vision.drawing_parser import DrawingParser


def make_asset(rel: str) -> AssetRecord:
    """构造测试用资产记录。"""
    path = config.SOURCE_DIR / rel
    ext = Path(rel).suffix
    return AssetRecord(asset_id="KB-test", rel_path=rel, file_name=Path(rel).name,
                       file_ext=ext, biz_category="test", size_bytes=path.stat().st_size,
                       source_hash="", repo_commit="test")


class TestParsers(unittest.TestCase):
    """解析器保真度测试。"""

    @classmethod
    def setUpClass(cls):
        cls.runner = ParseRunner()

    def test_markdown_table_and_heading(self):
        """Markdown：标题进入 section，表格转为二维数组。"""
        doc = MarkdownParser().parse(config.SOURCE_DIR / "repo/备件管理/备件安全库存表.md",
                                     make_asset("repo/备件管理/备件安全库存表.md"))
        tables = [b for b in doc.blocks if b.block_type == "table"]
        self.assertTrue(tables, "应解析出表格")
        self.assertEqual(tables[0].table[0][1], "备件名称")
        self.assertGreaterEqual(len(tables[0].table), 28)

    def test_pdf_cross_page_table(self):
        """PDF：跨两页的表合并为一张，行数与表头完整。"""
        doc = PDFParser().parse(config.SOURCE_DIR / "generated/pdf/备件安全库存表_跨页.pdf",
                                make_asset("generated/pdf/备件安全库存表_跨页.pdf"))
        tables = [b for b in doc.blocks if b.block_type == "table"]
        self.assertTrue(tables)
        self.assertEqual(len(tables[0].table) - 1, 27)
        self.assertTrue(tables[0].meta.get("cross_page"))

    def test_drawing_components_and_wires(self):
        """图纸：识别 6 个元件、至少 5 条连接，且能定位坐标。"""
        result = DrawingParser().recognize(config.SOURCE_DIR / "drawings/图纸_A_主起升变频控制回路.pdf")
        self.assertEqual(result["component_count"], 6)
        self.assertGreaterEqual(result["connection_count"], 5)
        self.assertIn("QF1", [c["code"] for c in result["components"]])
        self.assertTrue(all(len(c["bbox"]) == 4 for c in result["components"]))

    def test_ocr_sidecar(self):
        """图片：OCR 旁车文本可读，并保留 bbox。"""
        asset = make_asset("images/03-1工业多模态识别平台界面.png")
        from kb_engine.parsers.image_parser import ImageParser
        doc = ImageParser().parse(config.SOURCE_DIR / asset.rel_path, asset)
        self.assertTrue(any("多模态" in b.text for b in doc.blocks))


class TestExtraction(unittest.TestCase):
    """抽取数量与字段完整性。"""

    @classmethod
    def setUpClass(cls):
        assets = [a for a in AssetInventory().scan()
                  if a.rel_path.startswith("repo/") and a.rel_path.endswith(".md")
                  and any(k in a.rel_path for k in ["50个故障", "日点检", "备件", "红线", "设备台账", "应急预案"])]
        _, docs, _ = asyncio.run(ParseRunner().run(assets, 4))
        cls.items, cls.review = KnowledgeExtractor().run(docs)

    def test_counts(self):
        """50 案例 / 30 点检 / 27 备件 / 10 红线。"""
        by_type = {}
        for item in self.items:
            by_type[item.item_type] = by_type.get(item.item_type, 0) + 1
        self.assertEqual(by_type["fault_case"], 50)
        self.assertEqual(by_type["spare_part"], 27)
        self.assertEqual(by_type["check_rule"], 30)
        self.assertEqual(len([i for i in self.items if i.item_id.startswith("RL-")]), 10)

    def test_five_tuple_fields(self):
        """每个案例都含现象/排查/根因/方案/预防五段。"""
        for item in self.items:
            if item.item_type != "fault_case":
                continue
            for key in ["现象", "排查步骤", "根本原因", "处理方案", "预防措施"]:
                self.assertTrue(item.fields.get(key), f"{item.item_id} 缺 {key}")
            self.assertTrue(item.evidence and item.source_doc_id)

    def test_review_queue(self):
        """低置信度条目进入复核队列且带原因。"""
        self.assertGreater(len(self.review), 0)
        self.assertTrue(all(r.reason for r in self.review))


class TestChunking(unittest.TestCase):
    """切块约束：LOTO 同块、父子关系、幂等。"""

    @classmethod
    def setUpClass(cls):
        from kb_engine.embedding import EmbedderRegistry
        from kb_engine.vector_store import LocalVectorStore
        from kb_engine.eval import GoldenSetBuilder
        cls.GoldenSetBuilder = GoldenSetBuilder
        assets = [a for a in AssetInventory().scan()
                  if a.rel_path.startswith("repo/") and a.rel_path.endswith(".md")]
        _, cls.docs, _ = asyncio.run(ParseRunner().run(assets, 4))
        cls.items, _ = KnowledgeExtractor().run(cls.docs)
        cls.drawings = read_json(config.PARSED_DIR / "drawings.json", [])
        cls.embedder = EmbedderRegistry.get()
        cls.VectorStore = LocalVectorStore

    def test_anchor_case_not_split(self):
        """语义锚点：一个案例一个块，且安全条款与处理方案同块。"""
        chunks = AnchorChunker().chunk(self.docs, self.items, self.drawings)
        cases = [c for c in chunks if c.meta.get("item_type") == "fault_case"]
        self.assertEqual(len(cases), 50)
        loto = [c for c in cases if "安全红线" in c.text]
        self.assertTrue(loto)
        for chunk in loto:
            self.assertIn("处理方案", chunk.text)

    def test_parent_child_mapping(self):
        """Parent-Child：每个子块都能回填到父块。"""
        chunker = ParentChildChunker()
        children = chunker.chunk(self.docs, self.items, self.drawings)
        parents = {p.chunk_id for p in chunker.parents()}
        self.assertTrue(children)
        self.assertTrue(all(c.parent_id in parents for c in children))

    def test_vector_idempotent(self):
        """向量库幂等：同一批块重复写入第二次为 0。"""
        chunks = FixedChunker().chunk(self.docs, self.items, self.drawings)
        store = self.VectorStore(self.embedder)
        first = store.build(chunks, "test")
        second = store.build(chunks, "test")
        self.assertGreater(first, 0)
        self.assertEqual(second, 0)

    def test_golden_set_size(self):
        """Golden Set 至少 100 题。"""
        golden = self.GoldenSetBuilder().build(self.items, self.drawings)
        self.assertGreaterEqual(len(golden), 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)
