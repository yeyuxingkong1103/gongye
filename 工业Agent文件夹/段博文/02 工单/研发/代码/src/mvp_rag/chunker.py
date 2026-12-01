# -*- coding: utf-8 -*-
"""
通用固定字符切块器（MVP 基线，故意"无语义感知"）
=================================================
严格复刻 LangChain 的 RecursiveCharacterTextSplitter 行为：
    1. 先按第一个分隔符（\\n\\n）切；
    2. 片段仍超长就换下一个分隔符继续切；
    3. 切完的小片段按 chunk_size 贪心合并，相邻块保留 chunk_overlap 字符重叠。

为什么叫"故意保留缺陷"：
    - 它不知道"案例 14｜..."是一个语义单元，也不知道 Markdown 表格必须整体保留；
    - 因此会出现"表头在上一块、数据行在下一块"、"LOTO 安全首行被切走"等真实缺陷，
      这正是工单02 要抓包的 Badcase 来源（工单03 才用锚点分块修复）。
"""
from dataclasses import dataclass
from typing import List

from .config import SETTINGS
from .loader import Document


@dataclass
class Chunk:
    """一个检索切片。chunk_id 形如 "故障库/50个故障案例库.md#0007"。"""
    chunk_id: str
    doc_id: str
    source: str
    folder: str
    chunk_index: int
    text: str
    start: int          # 在原文中的起始字符位置（用于溯源定位）
    char_len: int       # 字符长度（白盒视图展示）

    def to_dict(self) -> dict:
        """转字典，供 Streamlit 卡片 / 评测 JSON 序列化使用。"""
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "source": self.source,
            "folder": self.folder,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "start": self.start,
            "char_len": self.char_len,
        }


class RecursiveCharacterTextSplitter:
    """递归字符切块器（与 LangChain 同名类的算法一致，去掉其依赖）。"""

    def __init__(self, chunk_size: int = None, chunk_overlap: int = None,
                 separators: tuple = None):
        self.chunk_size = chunk_size or SETTINGS.chunk_size
        self.chunk_overlap = chunk_overlap or SETTINGS.chunk_overlap
        self.separators = tuple(separators or SETTINGS.separators)
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap 必须小于 chunk_size")

    # ------------------------------------------------------------------ 对外
    def split_text(self, text: str) -> List[str]:
        """把一段文本切成若干块；先递归细分，再带重叠合并。"""
        if not text:
            return []
        pieces = self._split_recursive(text, list(self.separators))
        return self._merge(pieces)

    def split_documents(self, docs: List[Document]) -> List[Chunk]:
        """批量切分文档，并为每块记录来源、序号、起始偏移。"""
        chunks: List[Chunk] = []
        for doc in docs:
            cursor = 0
            for idx, piece in enumerate(self.split_text(doc.text)):
                # 用 find 定位片段在原文的位置：找不到（理论上不会）时退化为顺序游标
                pos = doc.text.find(piece, cursor)
                start = pos if pos >= 0 else cursor
                cursor = start + max(1, len(piece) - self.chunk_overlap)
                chunks.append(Chunk(
                    chunk_id="%s#%04d" % (doc.doc_id, idx),
                    doc_id=doc.doc_id,
                    source=doc.source,
                    folder=doc.folder,
                    chunk_index=idx,
                    text=piece,
                    start=start,
                    char_len=len(piece),
                ))
        return chunks

    # ------------------------------------------------------------------ 内部
    def _split_recursive(self, text: str, separators: List[str]) -> List[str]:
        """核心递归：按分隔符优先级切，超长片段继续降级切分。"""
        sep = separators[0]
        rest = separators[1:]
        pieces: List[str] = []

        if sep == "":
            # 最后一级：硬切，保证一定能在 chunk_size 内
            return [text[i:i + self.chunk_size] for i in range(0, len(text), self.chunk_size)]

        parts = text.split(sep)
        for i, part in enumerate(parts):
            # 把分隔符粘回片段尾部，尽量保持原文可读性
            piece = part + (sep if i < len(parts) - 1 else "")
            if len(piece) <= self.chunk_size * 0.6:
                # 小片段先原样保留，交给 _merge 统一合并
                pieces.append(piece)
            else:
                # 超长片段（如整张表格）继续用下一级分隔符切
                pieces.extend(self._split_recursive(piece, rest) if rest else
                              [piece[j:j + self.chunk_size] for j in range(0, len(piece), self.chunk_size)])
        return [p for p in pieces if p]

    def _merge(self, pieces: List[str]) -> List[str]:
        """贪心合并：把短片段拼到接近 chunk_size，并在块间保留重叠。"""
        result: List[str] = []
        current = ""
        for piece in pieces:
            if len(current) + len(piece) <= self.chunk_size:
                current += piece
                continue
            if current:
                result.append(current)
                # 重叠：取上一块末尾 overlap 个字符作为下一块开头
                overlap = current[-self.chunk_overlap:] if self.chunk_overlap else ""
                current = overlap + piece
            else:
                current = piece
        if current:
            result.append(current)
        # 二次硬切，兜住"单块仍超长"的极端情况
        final: List[str] = []
        for block in result:
            if len(block) <= self.chunk_size:
                final.append(block)
            else:
                for i in range(0, len(block), self.chunk_size - self.chunk_overlap):
                    final.append(block[i:i + self.chunk_size])
        return final
