# -*- coding: utf-8 -*-
"""固定字符切块器（无语义感知）。

对应基线要求：RecursiveCharacterTextSplitter(chunk_size=500,
chunk_overlap=50, separators=["\\n\\n", "\\n", " ", ""])。
本模块只做两件事：
  1) 调用通用递归字符切块器完成切分；
  2) 为每个切片附加"来源文档 + 最近上文标题"元数据，供白盒观测使用。

注意：最近标题只作为展示/评测元数据，**不参与切块决策**，因此不违背
"无语义感知切块"的基线约束；表格、代码块照样会被 500 字符强行截断。
"""
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .config import Config
from .loader import Document

try:  # 优先使用 LangChain 官方实现，保证与基线完全一致
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    _HAS_LANGCHAIN = True
except Exception:  # pragma: no cover - 仅在缺依赖时走兜底
    _HAS_LANGCHAIN = False


@dataclass
class Chunk:
    """一个固定字符切片。"""

    chunk_id: str
    doc_id: str
    section: str
    text: str
    start: int  # 在原文中的起始偏移

    @property
    def length(self) -> int:
        return len(self.text)


class _FallbackSplitter:
    """极简递归切块兜底实现（与 LangChain 行为近似，仅在缺依赖时使用）。"""

    def __init__(self, chunk_size: int, chunk_overlap: int, separators: Tuple[str, ...]):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = separators

    def split_text(self, text: str) -> List[str]:
        pieces = self._split(text, 0)
        return self._merge(pieces)

    def _split(self, text: str, sep_idx: int) -> List[str]:
        if len(text) <= self.chunk_size:
            return [text]
        if sep_idx >= len(self.separators):
            return [text[i : i + self.chunk_size] for i in range(0, len(text), self.chunk_size)]
        sep = self.separators[sep_idx]
        if sep == "":
            return self._split(text, sep_idx + 1)
        parts = text.split(sep)
        out: List[str] = []
        for i, part in enumerate(parts):
            seg = part + (sep if i < len(parts) - 1 else "")
            if len(seg) > self.chunk_size:
                out.extend(self._split(seg, sep_idx + 1))
            else:
                out.append(seg)
        return out

    def _merge(self, pieces: List[str]) -> List[str]:
        chunks: List[str] = []
        buf = ""
        for piece in pieces:
            if len(buf) + len(piece) <= self.chunk_size:
                buf += piece
            else:
                if buf:
                    chunks.append(buf)
                # 重叠：保留上一块尾部
                tail = buf[-self.chunk_overlap :] if self.chunk_overlap else ""
                buf = tail + piece
                while len(buf) > self.chunk_size:
                    chunks.append(buf[: self.chunk_size])
                    buf = buf[self.chunk_size - self.chunk_overlap :]
        if buf:
            chunks.append(buf)
        return chunks


class MDChunker:
    """把 Document 切成固定长度 Chunk，并附加来源与最近标题。"""

    _HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$", re.MULTILINE)

    def __init__(
        self,
        chunk_size: int = Config.CHUNK_SIZE,
        chunk_overlap: int = Config.CHUNK_OVERLAP,
        separators: Tuple[str, ...] = Config.SEPARATORS,
    ) -> None:
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = list(separators)
        if _HAS_LANGCHAIN:
            self._splitter = RecursiveCharacterTextSplitter(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                separators=self.separators,
                length_function=len,
            )
        else:  # 兜底
            self._splitter = _FallbackSplitter(chunk_size, chunk_overlap, separators)

    def _heading_positions(self, text: str) -> List[Tuple[int, str]]:
        """返回 (行首偏移, 标题文本) 列表。"""
        positions: List[Tuple[int, str]] = []
        for m in self._HEADING_RE.finditer(text):
            positions.append((m.start(), m.group(2).strip()))
        return positions

    @staticmethod
    def _section_for(pos: int, headings: List[Tuple[int, str]]) -> str:
        current = ""
        for h_pos, h_text in headings:
            if h_pos <= pos:
                current = h_text
            else:
                break
        return current

    def split_document(self, doc: Document) -> List[Chunk]:
        """切分单篇文档。"""
        texts = [t for t in self._splitter.split_text(doc.text) if t.strip()]
        headings = self._heading_positions(doc.text)
        chunks: List[Chunk] = []
        cursor = 0
        for idx, text in enumerate(texts):
            search_from = max(0, cursor - self.chunk_overlap)
            start = doc.text.find(text, search_from)
            if start < 0:  # 兜底：从当前游标向后找
                start = doc.text.find(text, cursor)
            if start < 0:
                start = cursor
            cursor = start + len(text)
            section = self._section_for(start, headings)
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#{idx:04d}",
                    doc_id=doc.doc_id,
                    section=section,
                    text=text,
                    start=start,
                )
            )
        return chunks

    def split_documents(self, docs: List[Document]) -> List[Chunk]:
        """切分多篇文档。"""
        all_chunks: List[Chunk] = []
        for doc in docs:
            all_chunks.extend(self.split_document(doc))
        return all_chunks
