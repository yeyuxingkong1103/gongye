# -*- coding: utf-8 -*-
"""PDF 多格式解析测试：页码、表格、图片登记。"""

import shutil
import unittest
from pathlib import Path

import fitz

from src.core.models import DocAsset
from src.knowledge.pdf_parser import PDFParser


class TestPDFParser(unittest.TestCase):
    """用合成 PDF 验证解析结构（不依赖外部文件）。"""

    @classmethod
    def setUpClass(cls):
        # 使用工作区内临时目录：Windows 沙箱/受限环境下系统 TEMP 可能不可写
        cls.tmp_dir = Path(__file__).resolve().parent / ".tmp_pdf"
        cls.tmp_dir.mkdir(exist_ok=True)
        cls.path = cls.tmp_dir / "sample.pdf"
        doc = fitz.open()
        page1 = doc.new_page()
        page1.insert_text((72, 72), "ERR04 Inverter Overcurrent", fontsize=14)
        page1.insert_text((72, 100), "Check IGBT module before restart.", fontsize=10)
        page2 = doc.new_page()
        page2.insert_text((72, 72), "Spare Parts", fontsize=14)
        x0, y0, w, h = 72, 90, 160, 24
        for r in range(3):
            page2.draw_line((x0, y0 + r * h), (x0 + 2 * w, y0 + r * h))
        for c in range(3):
            page2.draw_line((x0 + c * w, y0), (x0 + c * w, y0 + 2 * h))
        rows = [["Part", "Qty"], ["SP-INV-IGBT-03", "1"]]
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                page2.insert_text((x0 + c * w + 4, y0 + r * h + 16), cell, fontsize=10)
        doc.save(str(cls.path))
        doc.close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_parse_pages_and_tables(self):
        asset = DocAsset(asset_id="AST-PDF", file_name="sample.pdf", rel_path="sample.pdf",
                         category="test", file_type="pdf", size_bytes=0, sha256="")
        blocks = PDFParser().parse(self.path, asset)
        self.assertTrue(blocks)
        self.assertEqual(asset.page_count, 2)
        pages = {b.page for b in blocks}
        self.assertEqual(pages, {1, 2})
        self.assertTrue(any("ERR04" in b.text for b in blocks))
        self.assertTrue(any(b.block_type == "table" for b in blocks),
                        "应识别出表格块（或至少保留表格文本）")

    def test_parse_is_idempotent(self):
        asset = DocAsset(asset_id="AST-PDF2", file_name="sample.pdf", rel_path="sample.pdf",
                         category="test", file_type="pdf", size_bytes=0, sha256="")
        first = PDFParser().parse(self.path, asset)
        second = PDFParser().parse(self.path, asset)
        self.assertEqual(len(first), len(second))


if __name__ == "__main__":
    unittest.main()
