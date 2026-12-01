# -*- coding: utf-8 -*-
"""固定字符切块：复刻工单02 的 Baseline（500 字 / 50 字重叠）。"""
from typing import Dict, List

from .. import config
from ..models import Chunk, KnowledgeItem, ParsedDocument
from .base import BaseChunker


class FixedChunker(BaseChunker):
    """不感知语义，只按字符长度硬切，用于量化“分块破碎”的影响。"""

    strategy = "fixed"

    def chunk(self, docs: List[ParsedDocument], items: List[KnowledgeItem],
              drawings: List[Dict] = None) -> List[Chunk]:
        """逐文档拼接文本后按固定窗口切分。"""
        chunks: List[Chunk] = []
        for doc in docs:
            segments = [(b.text, b.section, b.page) for b in doc.blocks
                        if b.block_type in {"paragraph", "table", "heading"} and b.text]
            if not segments:
                continue
            offset_map = []          # [(start_offset, section, page)]
            full, cursor = "", 0
            for text, section, page in segments:
                offset_map.append((cursor, section, page))
                full += text + "\n"
                cursor = len(full)
            step = config.FIXED_CHUNK_SIZE - config.FIXED_OVERLAP
            for idx, start in enumerate(range(0, len(full), step)):
                piece = full[start:start + config.FIXED_CHUNK_SIZE]
                if len(piece.strip()) < 60:
                    continue
                section, page = self._locate(offset_map, start)
                chunks.append(self.make_chunk(doc, piece, section, idx, self.strategy,
                                              meta={"page": page, "char_start": start}))
        return chunks

    @staticmethod
    def _locate(offset_map: List[tuple], start: int):
        """根据字符偏移定位所属章节与页码。"""
        section, page = "", 0
        for off, sec, pg in offset_map:
            if off <= start:
                section, page = sec, pg
            else:
                break
        return section, page
