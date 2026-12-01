# -*- coding: utf-8 -*-
"""Parent-Child 分层切块：父块保留完整案例，子块用于精确召回。"""
from typing import Dict, List

from .. import config
from ..models import Chunk, KnowledgeItem, ParsedDocument
from .anchor import AnchorChunker
from .base import BaseChunker, split_sentences


class ParentChildChunker(BaseChunker):
    """先用语义锚点生成父块，再把父块切成短子块。

    检索时命中的是子块，返回给上层时用 parent_id 回填父块全文，
    既保证召回精度，又保证上下文完整（LOTO、跨页表头不丢）。
    """

    strategy = "child"

    def __init__(self) -> None:
        self.anchor = AnchorChunker()

    def chunk(self, docs: List[ParsedDocument], items: List[KnowledgeItem],
              drawings: List[Dict] = None) -> List[Chunk]:
        """返回子块列表；父块通过 `parents()` 单独导出。"""
        parents = self.anchor.chunk(docs, items, drawings)
        self._parents = parents
        children: List[Chunk] = []
        for parent in parents:
            if len(parent.text) <= int(config.CHILD_MAX_CHARS * 1.2):
                # 短条目（备件/设备/单条制度）不再切分，避免把唯一答案切碎
                children.append(self._single_child(parent))
                continue
            pieces = split_sentences(parent.text, config.CHILD_MAX_CHARS)
            if not pieces:
                pieces = [parent.text]
            for idx, piece in enumerate(pieces):
                if len(piece.strip()) < 20 and len(pieces) > 1:
                    continue
                # 子块补上所属章节，避免脱离父块后丢失“这是哪台设备/哪个案例”的上下文
                prefix = parent.section.strip()
                text = piece.strip()
                if prefix and prefix not in text:
                    text = f"{prefix}：{text}"
                child = Chunk(
                    chunk_id=f"child-{parent.chunk_id[-8:]}-{idx:02d}",
                    doc_id=parent.doc_id,
                    asset_id=parent.asset_id,
                    strategy=self.strategy,
                    text=text,
                    parent_id=parent.chunk_id,
                    section=parent.section,
                    page=parent.page,
                    entity_id=parent.entity_id,
                    memory_type="long_term",
                    meta={**parent.meta, "parent_text_len": len(parent.text)},
                )
                children.append(child)
        return children

    def parents(self) -> List[Chunk]:
        """返回父块列表（供接口按 parent_id 回填）。"""
        return getattr(self, "_parents", [])

    @staticmethod
    def _single_child(parent: Chunk) -> Chunk:
        """短父块对应唯一子块，内容与父块一致，保证答案不被切碎。"""
        return Chunk(
            chunk_id=f"child-{parent.chunk_id[-8:]}-00",
            doc_id=parent.doc_id, asset_id=parent.asset_id, strategy="child",
            text=parent.text, parent_id=parent.chunk_id, section=parent.section,
            page=parent.page, entity_id=parent.entity_id, memory_type="long_term",
            meta={**parent.meta, "parent_text_len": len(parent.text)},
        )
