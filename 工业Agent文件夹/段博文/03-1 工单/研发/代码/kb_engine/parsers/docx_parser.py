# -*- coding: utf-8 -*-
"""DOCX 解析器：标题样式 + 段落 + 表格。"""
from pathlib import Path
from typing import List

from docx import Document

from ..models import AssetRecord, ParsedBlock
from ..utils import normalize_text
from .base import BaseParser, make_block, table_to_text


class DocxParser(BaseParser):
    """基于 python-docx 的结构化解析。"""

    name = "python-docx"

    def parse_blocks(self, path: Path, asset: AssetRecord) -> List[ParsedBlock]:
        """按文档顺序遍历段落与表格，保留标题层级。"""
        doc = Document(str(path))
        blocks: List[ParsedBlock] = []
        section = ""

        for para in doc.paragraphs:
            text = normalize_text(para.text)
            if not text:
                continue
            style = (para.style.name or "").lower()
            if style.startswith("heading"):
                section = text
                blocks.append(make_block(len(blocks) + 1, "heading", text, section,
                                         meta={"style": style}))
            else:
                blocks.append(make_block(len(blocks) + 1, "paragraph", text, section))

        for table in doc.tables:
            rows = [[normalize_text(cell.text) for cell in row.cells] for row in table.rows]
            if rows:
                blocks.append(make_block(len(blocks) + 1, "table", table_to_text(rows),
                                         section, table=rows, meta={"rows": len(rows)}))
        return blocks
