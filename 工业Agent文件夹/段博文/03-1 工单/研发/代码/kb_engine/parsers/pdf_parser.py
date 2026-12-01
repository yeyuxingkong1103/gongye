# -*- coding: utf-8 -*-
"""PDF 解析器：文本块 + 表格重建 + 跨页表格合并。

工业 PDF 的两大坑：
1. 跨页表格第二页可能没有表头（或只有“续表”）——必须按表头签名与页码连续性合并；
2. 表格文本会被 `get_text` 再次当普通段落输出——需要按 bbox 重叠剔除，避免重复入库。
"""
from pathlib import Path
from typing import List

import pymupdf

from ..models import AssetRecord, ParsedBlock
from ..utils import normalize_text
from .base import BaseParser, make_block, table_to_text


class PDFParser(BaseParser):
    """基于 PyMuPDF 的版面解析器。"""

    name = "mineru-pymupdf"   # 生产环境可替换为 MinerU 服务，接口保持一致

    def parse_blocks(self, path: Path, asset: AssetRecord) -> List[ParsedBlock]:
        """按页解析文本与表格，并合并跨页表格。"""
        doc = pymupdf.open(str(path))
        blocks: List[ParsedBlock] = []
        tables_all: List[dict] = []

        for pno, page in enumerate(doc, start=1):
            table_boxes = []
            for tab in page.find_tables().tables:
                rows = [[normalize_text(c or "") for c in row] for row in tab.extract()]
                rows = [r for r in rows if any(r)]
                if len(rows) >= 2:
                    table_boxes.append(pymupdf.Rect(tab.bbox))
                    tables_all.append({"page": pno, "rows": rows,
                                       "bbox": list(tab.bbox), "y1": tab.bbox[3]})
            # 正文块：剔除落在表格区域内的文本，防止重复
            for raw in page.get_text("dict")["blocks"]:
                if raw.get("type") != 0:
                    continue
                bbox = pymupdf.Rect(raw["bbox"])
                if any(abs(bbox & tb) > 0.5 * abs(bbox) for tb in table_boxes if abs(bbox) > 0):
                    continue
                text = "".join(span["text"] for line in raw["lines"] for span in line["spans"])
                text = normalize_text(text)
                if text:
                    blocks.append(make_block(len(blocks) + 1, "paragraph", text,
                                             page=pno, bbox=[round(v, 1) for v in raw["bbox"]]))
            blocks.append(make_block(len(blocks) + 1, "page_marker", f"第 {pno} 页",
                                     page=pno, meta={"page_height": round(page.rect.height, 1)}))

        for merged in self._merge_cross_page(tables_all):
            blocks.append(make_block(
                len(blocks) + 1, "table", table_to_text(merged["rows"]), page=merged["page"],
                table=merged["rows"],
                meta={"merged_pages": merged["pages"], "cross_page": merged["cross_page"]},
            ))
        asset.page_count = doc.page_count
        return blocks

    @staticmethod
    def _signature(header: List[str]) -> str:
        """表头签名：去掉空白与序号列差异后拼接。"""
        return "|".join(h.strip() for h in header)

    def _merge_cross_page(self, tables: List[dict]) -> List[dict]:
        """把相邻页、表头相同的表格合并为一张逻辑表。"""
        merged: List[dict] = []
        for tab in tables:
            rows = tab["rows"]
            if merged and tab["page"] == merged[-1]["pages"][-1] + 1 and rows:
                prev = merged[-1]
                same_header = self._signature(rows[0]) == self._signature(prev["rows"][0])
                has_continue = any("续表" in c for c in rows[0])
                if same_header or has_continue:
                    body = rows[1:] if same_header else rows
                    prev["rows"].extend(body)                 # 追加续页数据行
                    prev["pages"].append(tab["page"])         # 记录跨页页码
                    prev["cross_page"] = True
                    prev["page"] = prev["pages"][0]
                    continue
            merged.append({"page": tab["page"], "pages": [tab["page"]],
                           "rows": rows, "cross_page": False})
        return merged
