# -*- coding: utf-8 -*-
"""语义锚点切块：按设备、故障案例、点检规则、安全条款、备件等业务锚点切分。"""
from typing import Dict, List

from .. import config
from ..models import Chunk, KnowledgeItem, ParsedDocument
from ..utils import short_hash
from .base import BaseChunker, item_to_text, split_sentences


class AnchorChunker(BaseChunker):
    """锚点优先、章节兜底。

    关键约束（来自工单）：
    - 一个故障案例的“现象/排查/根因/方案/预防”必须留在同一块；
    - 跨页表格必须携带表头（item_to_text 已包含表头字段名）；
    - LOTO 安全警告与维修步骤不分离（故障条目的 safety_rules 写在同一块）。
    """

    strategy = "anchor"

    def chunk(self, docs: List[ParsedDocument], items: List[KnowledgeItem],
              drawings: List[Dict] = None) -> List[Chunk]:
        """先生成知识条目块，再为未覆盖文档生成章节块。"""
        doc_by_id = {d.doc_id: d for d in docs}
        chunks: List[Chunk] = []
        covered = set()
        for item in items:
            doc = doc_by_id.get(item.source_doc_id)
            if not doc:
                continue
            covered.add(doc.doc_id)
            text = item_to_text(item)
            chunks.append(self.make_chunk(
                doc, text, item.source_anchor, len(chunks), self.strategy,
                entity_id=(item.entities[0] if item.entities else ""),
                meta={"item_id": item.item_id, "item_type": item.item_type,
                      "confidence": item.confidence},
            ))
        # 图纸摘要作为独立锚点
        for drawing in drawings or []:
            pseudo = ParsedDocument(doc_id=drawing["doc_id"], asset_id=drawing["asset_id"],
                                    title=drawing["title"], doc_type="drawing")
            chunks.append(self.make_chunk(
                pseudo, drawing["summary"], drawing["title"], len(chunks), self.strategy,
                entity_id=drawing.get("entity_id", ""),
                meta={"drawing_id": drawing["drawing_id"], "item_type": "drawing"},
            ))
        # 未抽取的文档按章节兜底，保证覆盖 8 大目录
        for doc in docs:
            if doc.doc_id in covered:
                continue
            chunks.extend(self._section_chunks(doc, len(chunks)))
        return chunks

    def _section_chunks(self, doc: ParsedDocument, offset: int) -> List[Chunk]:
        """按标题聚合段落，超过上限再按句子切分。"""
        chunks, buf, section = [], "", doc.title
        for block in doc.blocks:
            if block.block_type == "heading":
                if buf.strip():
                    chunks.extend(self._emit(doc, buf, section, offset + len(chunks)))
                buf, section = "", block.section or block.text
                continue
            if block.block_type == "page_marker" or not block.text:
                continue
            if len(buf) + len(block.text) > config.ANCHOR_MAX_CHARS and buf:
                chunks.extend(self._emit(doc, buf, section, offset + len(chunks)))
                buf = ""
            buf += block.text + "\n"
        if buf.strip():
            chunks.extend(self._emit(doc, buf, section, offset + len(chunks)))
        return chunks

    def _emit(self, doc: ParsedDocument, text: str, section: str, index: int) -> List[Chunk]:
        """超长章节按句切分，但保留同一 section 元数据。"""
        pieces = split_sentences(text, config.ANCHOR_MAX_CHARS)
        if not pieces:
            pieces = [text]
        return [self.make_chunk(doc, piece, section, index + i, self.strategy,
                                meta={"item_type": "section",
                                      "section_hash": short_hash(section, 6)})
                for i, piece in enumerate(pieces)]
