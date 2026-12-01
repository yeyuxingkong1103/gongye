# -*- coding: utf-8 -*-
"""XLSX 解析器：把每个工作表转换为一张结构化表格。"""
from pathlib import Path
from typing import List

from openpyxl import load_workbook

from ..models import AssetRecord, ParsedBlock
from ..utils import normalize_text
from .base import BaseParser, make_block, table_to_text


class XlsxParser(BaseParser):
    """基于 openpyxl 的只读解析，保留工作表名与行列结构。"""

    name = "openpyxl"

    def parse_blocks(self, path: Path, asset: AssetRecord) -> List[ParsedBlock]:
        """逐工作表读取非空单元格，合并单元格取左上角值。"""
        wb = load_workbook(str(path), data_only=True, read_only=True)
        blocks: List[ParsedBlock] = []
        for ws in wb.worksheets:
            rows: List[List[str]] = []
            for row in ws.iter_rows(values_only=True):
                cells = [normalize_text("" if v is None else str(v)) for v in row]
                if any(cells):
                    rows.append(cells)
            if not rows:
                continue
            blocks.append(make_block(len(blocks) + 1, "heading", f"工作表：{ws.title}", ws.title))
            blocks.append(make_block(len(blocks) + 1, "table", table_to_text(rows), ws.title,
                                     table=rows, meta={"sheet": ws.title, "rows": len(rows)}))
            # 合计行/备注行单独保留，避免表格过滤器把说明吃掉
            for row in rows:
                text = " ".join(c for c in row if c)
                if text.startswith(("注", "说明", "合计")):
                    blocks.append(make_block(len(blocks) + 1, "paragraph", text, ws.title))
        wb.close()
        return blocks
