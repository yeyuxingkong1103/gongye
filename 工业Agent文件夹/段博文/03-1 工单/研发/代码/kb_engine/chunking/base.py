# -*- coding: utf-8 -*-
"""切块基类与公共函数。"""
from abc import ABC, abstractmethod
from typing import Dict, List

from ..models import Chunk, KnowledgeItem, ParsedDocument
from ..utils import short_hash


class BaseChunker(ABC):
    """切块器接口：输入文档/知识条目，输出带元数据的 Chunk 列表。"""

    strategy = "base"

    @abstractmethod
    def chunk(self, docs: List[ParsedDocument], items: List[KnowledgeItem],
              drawings: List[Dict] = None) -> List[Chunk]:
        """执行切块。"""

    def make_chunk(self, doc: ParsedDocument, text: str, section: str, index: int,
                   strategy: str, entity_id: str = "", parent_id: str = "",
                   meta: Dict = None) -> Chunk:
        """生成 Chunk ID：策略+文档+序号+内容哈希，保证同一内容 ID 稳定。"""
        chunk_id = f"{strategy}-{short_hash(doc.doc_id + section + str(index) + text[:40], 14)}"
        return Chunk(
            chunk_id=chunk_id,
            doc_id=doc.doc_id,
            asset_id=doc.asset_id,
            strategy=strategy,
            text=text.strip(),
            parent_id=parent_id,
            section=section,
            page=int((meta or {}).get("page", 0)),
            entity_id=entity_id or (meta or {}).get("entity_id", ""),
            memory_type="long_term",
            meta={**(meta or {}), "doc_title": doc.title,
                  "biz_category": doc.meta.get("biz_category", ""),
                  "rel_path": doc.meta.get("rel_path", "")},
        )


def item_to_text(item: KnowledgeItem) -> str:
    """把知识条目序列化为“标题 + 字段”的可检索文本。"""
    lines = [item.title]
    for key, value in item.fields.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, list):
            value = "、".join(str(v) for v in value)
        lines.append(f"{key}：{value}")
    return "\n".join(lines)


def split_sentences(text: str, max_chars: int) -> List[str]:
    """按中文句号/分号/换行切句并合并到不超过 max_chars 的片段。"""
    import re
    parts = re.split(r"(?<=[。；！？\n])", text)
    chunks, buf = [], ""
    for part in parts:
        if not part:
            continue
        if len(buf) + len(part) <= max_chars:
            buf += part
        else:
            if buf:
                chunks.append(buf.strip())
            buf = part
    if buf.strip():
        chunks.append(buf.strip())
    return chunks
