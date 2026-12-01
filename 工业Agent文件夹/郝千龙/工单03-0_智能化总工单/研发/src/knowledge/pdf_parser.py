# -*- coding: utf-8 -*-
"""PDF 文档解析器（多格式解析能力，工单 03-1 任务 2）。

基于 PyMuPDF（fitz）实现：
* 按页抽取文本块，保留页码（PDF 场景 page 为真实页码）；
* 表格识别：优先使用 ``page.find_tables()``，失败时退化为文本块；
* 图片登记：记录图片数量与页码，交由 MinerU/Qwen-VL 做后续图文理解；
* 与 Markdown 解析器输出同一 ``Block`` 结构，供统一切块。

局限：扫描件 OCR、CAD 图纸解析需要 GPU 侧 MinerU/PaddleOCR，本模块保留
``ocr_enabled`` 开关与接入点，未在本机启用时不伪造识别结果。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List

from src.core.models import Block, DocAsset


class PDFParser:
    """PDF -> 结构化 Block。"""

    def __init__(self, ocr_enabled: bool = False) -> None:
        self.ocr_enabled = ocr_enabled

    # ------------------------------------------------------------------
    def parse(self, path: str | Path, asset: DocAsset) -> List[Block]:
        import fitz  # PyMuPDF

        path = Path(path)
        doc = fitz.open(str(path))
        blocks: List[Block] = []
        order = 0
        section = ""
        for page_no, page in enumerate(doc, start=1):
            # 1) 表格（若版本支持）
            table_rects = []
            try:
                tables = page.find_tables()
                for table in tables.tables:
                    rows = table.extract()
                    text = "\n".join("| " + " | ".join(str(c or "") for c in row) + " |"
                                     for row in rows)
                    blocks.append(Block(
                        block_id=f"{asset.asset_id}-P{page_no}-T{order:03d}",
                        doc_id=asset.asset_id, block_type="table", text=text,
                        section=section, page=page_no, order=order,
                        meta={"source": asset.file_name, "table_rows": len(rows)},
                    ))
                    table_rects.append(fitz.Rect(table.bbox))
                    order += 1
            except Exception:                                # noqa: BLE001
                pass

            # 2) 文本块（跳过表格区域，避免重复）
            for block in page.get_text("blocks"):
                x0, y0, x1, y1, text, *_ = block
                rect = fitz.Rect(x0, y0, x1, y1)
                if any(rect.intersects(t) for t in table_rects):
                    continue
                text = text.strip()
                if not text:
                    continue
                is_heading = len(text) <= 40 and not text.endswith(("。", "；", ";"))
                if is_heading:
                    section = text
                blocks.append(Block(
                    block_id=f"{asset.asset_id}-P{page_no}-B{order:03d}",
                    doc_id=asset.asset_id,
                    block_type="heading" if is_heading else "paragraph",
                    text=text, section=section, level=2 if is_heading else 0,
                    page=page_no, order=order,
                    meta={"source": asset.file_name, "page": page_no},
                ))
                order += 1

            # 3) 图片登记（OCR 未启用时只登记，不编造内容）
            images = page.get_images(full=True)
            if images:
                blocks.append(Block(
                    block_id=f"{asset.asset_id}-P{page_no}-I{order:03d}",
                    doc_id=asset.asset_id, block_type="image",
                    text=f"[图片 x{len(images)}，OCR未启用]", section=section,
                    page=page_no, order=order,
                    meta={"source": asset.file_name, "image_count": len(images),
                          "ocr": "disabled" if not self.ocr_enabled else "pending"},
                ))
                order += 1
        asset.page_count = doc.page_count
        asset.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        doc.close()
        return blocks

    # ------------------------------------------------------------------
    @staticmethod
    def supported() -> Dict[str, Any]:
        return {"formats": ["pdf"], "engine": "PyMuPDF",
                "ocr": "MinerU/PaddleOCR 接入点（未在本机启用）"}
