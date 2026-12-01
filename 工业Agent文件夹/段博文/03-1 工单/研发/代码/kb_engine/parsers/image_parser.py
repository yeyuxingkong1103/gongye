# -*- coding: utf-8 -*-
"""图片解析器：OCR 结果 → 可检索文本块，并保留坐标与置信度。"""
from pathlib import Path
from typing import List

from ..models import AssetRecord, ParsedBlock
from .base import BaseParser, make_block
from ..vision.ocr_adapter import OCRRegistry


class ImageParser(BaseParser):
    """把图片中的文字识别为块；低置信度文字标记人工复核。"""

    name = "ocr"

    def __init__(self) -> None:
        self.ocr = OCRRegistry()

    def parse_blocks(self, path: Path, asset: AssetRecord) -> List[ParsedBlock]:
        """按 OCR 行生成段落块，聚合为“图片摘要”块便于检索。"""
        lines = self.ocr.recognize(path)
        blocks: List[ParsedBlock] = []
        low_conf = 0
        for line in lines:
            if line.get("needs_review") or line.get("confidence", 0) < 0.6:
                low_conf += 1
            blocks.append(make_block(
                len(blocks) + 1, "paragraph", line["text"], section=path.stem, page=1,
                bbox=line.get("bbox"), meta={"confidence": line.get("confidence", 0.0),
                                             "source": "ocr"},
            ))
        summary = "；".join(b.text for b in blocks if b.text)
        blocks.insert(0, make_block(
            0, "image", summary, section=path.stem, page=1,
            image_path=str(path),
            meta={"ocr_lines": len(lines), "low_confidence_lines": low_conf,
                  "ocr_mode": self.ocr.mode,
                  "needs_review": low_conf > max(2, len(lines) // 3)},
        ))
        return blocks
