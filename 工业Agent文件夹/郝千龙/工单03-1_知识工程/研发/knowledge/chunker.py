# -*- coding: utf-8 -*-
"""工业文档切块器：固定切块 / 语义锚点切块 / Parent-Child 分层切块。

工单 02 的 Baseline 故意使用无语义的固定字符切块，用于对照；
工单 03-1 要求升级为语义锚点切块，并额外实现 Parent-Child 分层切块。

本模块提供三种策略，共用同一接口 ``split(doc_id, blocks, text) -> List[Chunk]``，
以便在同一 Golden Test Set 上做 Hit@3 对比实验。
"""

from __future__ import annotations

import re
from typing import Dict, List

from src.core.models import Block, Chunk


# 章节锚点：一级/二级标题，以及"案例 XX"、"第X章"、"表 X"等业务锚点
ANCHOR_PATTERN = re.compile(r"^(案例\s*\d+|第[一二三四五六七八九十]+[章节]|附录|表\s*\d+)")
SAFETY_PATTERN = re.compile(r"(LOTO|停电|验电|放电|接地|挂牌|上锁|高压|安全红线)")


class FixedChunker:
    """固定字符切块（工单 02 Baseline）。

    chunk_size=500 / overlap=50，按段落 -> 句子 -> 字符逐级回退，
    不感知表格与安全警告框，因此会复现"表头丢失、LOTO 脱落"的缺陷。
    """

    schema = "fixed"

    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 50) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def split(self, doc_id: str, blocks: List[Block], text: str) -> List[Chunk]:
        pieces: List[str] = []
        start = 0
        n = len(text)
        while start < n:
            end = min(start + self.chunk_size, n)
            pieces.append(text[start:end])
            if end >= n:
                break
            start = max(0, end - self.chunk_overlap)
        chunks = []
        for idx, piece in enumerate(pieces):
            chunks.append(Chunk(
                chunk_id=Chunk.make_id(doc_id, self.schema, idx, piece),
                doc_id=doc_id, text=piece,
                source="", section="", page=1, schema=self.schema,
            ))
        return chunks


class AnchorChunker:
    """工业语义锚点切块。

    规则（对应工单 03-1 任务 4）：
    1. 以设备/系统/部件/故障案例/安全规程为锚点聚合；
    2. 表格整体保留，绝不跨块切断；
    3. 含 LOTO/安全红线的段落与其后续步骤合并，禁止分离；
    4. 每个 Chunk 附带来源、章节、设备、故障码等元数据。
    """

    schema = "anchor"

    def __init__(self, max_chars: int = 900, min_chars: int = 120) -> None:
        self.max_chars = max_chars
        self.min_chars = min_chars

    @staticmethod
    def _is_anchor(block: Block) -> bool:
        if block.block_type != "heading":
            return False
        return block.level <= 2 or bool(ANCHOR_PATTERN.match(block.text))

    def split(self, doc_id: str, blocks: List[Block], text: str) -> List[Chunk]:
        chunks: List[Chunk] = []
        buffer: List[Block] = []
        section = ""
        seq = 0

        def flush() -> None:
            nonlocal buffer, seq
            if not buffer:
                return
            content = "\n".join(b.text for b in buffer).strip()
            if content:
                meta = self._merge_meta(buffer)
                chunks.append(Chunk(
                    chunk_id=Chunk.make_id(doc_id, self.schema, seq, content),
                    doc_id=doc_id, text=content,
                    source=buffer[0].meta.get("source", ""),
                    section=buffer[0].section or section,
                    page=buffer[0].page,
                    device=meta.get("device"),
                    fault_code=meta.get("fault_code"),
                    component_id=meta.get("component_id"),
                    entity_id=meta.get("fault_code") or meta.get("component_id") or meta.get("device"),
                    schema=self.schema,
                    data_status="SYNTHETIC_SUPPLEMENT" if meta.get("is_synthetic") else "REAL",
                ))
                seq += 1
            buffer = []

        for block in blocks:
            if self._is_anchor(block) and buffer:
                flush()
            if block.block_type == "heading":
                section = block.text
                buffer.append(block)
                continue
            # 表格整体保留：若加入会超限，则先落盘，再单独成块
            if block.block_type == "table" and self._current_len(buffer) + len(block.text) > self.max_chars:
                if not (len(buffer) == 1 and buffer[0].block_type == "heading"):
                    flush()
                buffer.append(block)
                continue
            # 安全段落与后续步骤强绑定：不在此处切分
            if self._current_len(buffer) + len(block.text) > self.max_chars and not self._has_safety(buffer):
                # 仅有标题时禁止落盘，避免产生"孤立标题"切片
                if not (len(buffer) == 1 and buffer[0].block_type == "heading"):
                    flush()
            buffer.append(block)
        flush()
        return chunks

    @staticmethod
    def _current_len(buffer: List[Block]) -> int:
        return sum(len(b.text) for b in buffer)

    @staticmethod
    def _has_safety(buffer: List[Block]) -> bool:
        """判断当前缓冲区是否包含安全红线，若是则继续吸附后续步骤。"""
        return any(SAFETY_PATTERN.search(b.text) for b in buffer[-2:])

    @staticmethod
    def _merge_meta(blocks: List[Block]) -> Dict[str, str | None]:
        """合并块级元数据：故障码/元器件/设备取首个非空值。"""
        merged: Dict[str, str | None] = {"device": None, "fault_code": None,
                                         "component_id": None, "is_synthetic": None}
        for b in blocks:
            meta = b.meta or {}
            for key in ("device", "fault_code", "component_id", "is_synthetic"):
                if merged.get(key) is None and meta.get(key) is not None:
                    merged[key] = meta[key]
        return merged


class ParentChildChunker:
    """Parent-Child 分层切块。

    * Parent Chunk：完整章节，用于上下文补全；
    * Child Chunk：章节内段落/表格，用于精确召回。
    Child 命中后由检索层回溯 Parent 文本注入 Prompt，兼顾精度与上下文完整性。
    """

    schema = "parent_child"

    def __init__(self, child_max_chars: int = 420, parent_max_chars: int = 1600) -> None:
        self.child_max_chars = child_max_chars
        self.parent_max_chars = parent_max_chars
        self._anchor = AnchorChunker(max_chars=parent_max_chars)

    def split(self, doc_id: str, blocks: List[Block], text: str) -> List[Chunk]:
        parents = self._anchor.split(doc_id, blocks, text)
        chunks: List[Chunk] = []
        for p_idx, parent in enumerate(parents):
            parent.chunk_type = "parent"
            parent.chunk_id = Chunk.make_id(doc_id, f"{self.schema}_P", p_idx, parent.text)
            chunks.append(parent)
            children = self._split_children(parent.text, self.child_max_chars)
            for c_idx, child_text in enumerate(children):
                chunks.append(Chunk(
                    chunk_id=Chunk.make_id(doc_id, f"{self.schema}_C", c_idx, child_text),
                    doc_id=doc_id, text=child_text, source=parent.source,
                    section=parent.section, page=parent.page,
                    device=parent.device, fault_code=parent.fault_code,
                    component_id=parent.component_id, entity_id=parent.entity_id,
                    chunk_type="child", parent_id=parent.chunk_id,
                    schema=self.schema, data_status=parent.data_status,
                ))
        return chunks

    @staticmethod
    def _split_children(text: str, max_chars: int) -> List[str]:
        """按行聚合子块，表格行不拆分。"""
        lines = [ln for ln in text.splitlines() if ln.strip()]
        children, buffer = [], []
        for ln in lines:
            if len("\n".join(buffer + [ln])) > max_chars and buffer:
                children.append("\n".join(buffer))
                buffer = []
            buffer.append(ln)
        if buffer:
            children.append("\n".join(buffer))
        return children


def build_all_schemes(docs: Dict[str, Dict], config: Dict) -> Dict[str, List[Chunk]]:
    """对全部文档同时生成三种切块方案，供对比评测使用。"""
    fixed = FixedChunker(**config.get("fixed", {}))
    anchor = AnchorChunker(**config.get("anchor", {}))
    pc = ParentChildChunker(**config.get("parent_child", {}))
    result: Dict[str, List[Chunk]] = {"fixed": [], "anchor": [], "parent_child": []}
    for doc_id, payload in docs.items():
        blocks: List[Block] = payload["blocks"]
        text: str = payload["text"]
        source: str = payload["source"]
        for b in blocks:
            b.section = b.section or payload.get("title", "")
            b.meta.setdefault("source", source)
        for name, scheme in (("fixed", fixed), ("anchor", anchor), ("parent_child", pc)):
            part = scheme.split(doc_id, blocks, text)
            for c in part:
                if not c.source:
                    c.source = source
            result[name].extend(part)
    return result
