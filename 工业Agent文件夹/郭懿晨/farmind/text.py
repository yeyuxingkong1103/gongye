"""分块与分词。

包含三种切块策略，对应工单02~04 的对照实验：
- FixedChunker：通用固定字符切块（工单02 Baseline，故意不感知语义）。
- AnchorChunker：工业语义锚点切块（按案例/章节，保护表格与 LOTO）。
- ParentChildBuilder：Parent-Child 分层切块（Child 精确召回 + Parent 补全）。
"""

from __future__ import annotations

import hashlib
import re
from typing import Dict, List, Optional, Tuple

import jieba

from .config import get_settings
from .loader import CaseParser, KbLoader
from .models import Chunk, Document

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")


def stable_hash(text: str, length: int = 10) -> str:
    """稳定短哈希，用于生成可复现的 Chunk ID。"""
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:length]


def tokenize(text: str) -> List[str]:
    """中文分词 + 工业代码整体保留，供 BM25 使用。"""
    tokens: List[str] = []
    # 先抽出工业代码，避免被 jieba 拆碎
    for code in CODE_PATTERN.findall(text):
        tokens.append(code.lower())
    for word in jieba.cut(text):
        w = word.strip()
        if w:
            tokens.append(w.lower())
    return tokens


def split_table_units(title: str, body: str) -> List[Tuple[str, Dict]]:
    """把段落切成「文本单元」与「表头+单行」表格单元。

    大表按行拆成独立单元，但每个单元都带上表头，解决固定切块
    「跨页/长表丢表头导致参数错位」的缺陷（工单03-1 核心要求）。
    """
    units: List[Tuple[str, Dict]] = []
    text_buf: List[str] = []

    def flush_text() -> None:
        text = "\n".join(text_buf).strip()
        if text:
            units.append((f"## {title}\n{text}", {"kind": "text"}))
        text_buf.clear()

    lines = body.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("|") and line.endswith("|"):
            block: List[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            flush_text()
            header = block[0]
            data_rows = [r for r in block[1:] if "---" not in r]
            if len(data_rows) <= 1:
                units.append((f"## {title}\n" + "\n".join(block), {"kind": "table"}))
            else:
                for row in data_rows:
                    units.append((f"## {title}\n{header}\n{row}",
                                  {"kind": "table_row", "rows": len(data_rows)}))
            continue
        text_buf.append(lines[i])
        i += 1
    flush_text()
    return units


class FixedChunker:
    """通用固定字符切块：按 chunk_size 滑窗，可设 overlap。

    这是工单02 的 Baseline——不感知版面语义，会切断 Markdown 表格与
    LOTO 安全段落，正是后续要对照的缺陷来源。
    """

    def __init__(self, chunk_size: Optional[int] = None, overlap: Optional[int] = None) -> None:
        cfg = get_settings()
        self.chunk_size = chunk_size or cfg.fixed_chunk_size
        self.overlap = overlap if overlap is not None else cfg.fixed_chunk_overlap

    def chunk_text(self, text: str) -> List[str]:
        """滑动窗口切块，保证前进步长 > 0 防止死循环。"""
        if len(text) <= self.chunk_size:
            return [text] if text.strip() else []
        step = max(1, self.chunk_size - self.overlap)
        chunks = []
        for start in range(0, len(text), step):
            piece = text[start:start + self.chunk_size]
            if piece.strip():
                chunks.append(piece)
            if start + self.chunk_size >= len(text):
                break
        return chunks

    def chunk_document(self, doc: Document) -> List[Chunk]:
        """把整篇文档切成 Chunk 列表（带基础溯源元数据）。"""
        chunks = []
        for i, piece in enumerate(self.chunk_text(doc.content)):
            cid = f"FX-{doc.doc_id}-{i}-{stable_hash(piece)}"
            chunks.append(Chunk(
                chunk_id=cid, doc_id=doc.doc_id, source=doc.source,
                section=f"片段{i + 1}", content=piece, page=0,
                metadata={"strategy": "fixed", "order": i},
            ))
        return chunks


class AnchorChunker:
    """工业语义锚点切块。

    规则：
    1. 故障案例以「案例」为单位切块，五段式内容（含安全段）不拆开；
    2. 普通文档按 Markdown 标题切段，整张表格作为不可分割单元；
    3. 每个 Chunk 附带来源、章节、设备/故障码等元数据。
    """

    def __init__(self) -> None:
        self.cfg = get_settings()
        self._case_parser = CaseParser()

    @staticmethod
    def _split_by_heading(content: str) -> List[Tuple[str, str]]:
        """按 ## / ### 标题切段，返回 [(标题, 正文)]；表格保持完整。"""
        pattern = re.compile(r"^#{2,3}\s+(.+)$", re.M)
        matches = list(pattern.finditer(content))
        if not matches:
            return [("全文", content)]
        sections = []
        for idx, m in enumerate(matches):
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
            sections.append((m.group(1).strip(), content[start:end].strip()))
        return sections

    def chunk_case_library(self) -> List[Chunk]:
        """案例库按案例切块（五段式整体保留，LOTO 不脱离步骤）。"""
        cases = self._case_parser.parse_case_library()
        chunks = []
        for case in cases:
            text = (
                f"【{case.title}】\n现象：{case.phenomenon}\n"
                f"排查步骤：{'；'.join(case.steps)}\n根本原因：{case.root_cause}\n"
                f"处理方案：{case.solution}\n预防措施：{case.prevention}"
            )
            cid = f"AN-{case.case_id}-{stable_hash(text)}"
            chunks.append(Chunk(
                chunk_id=cid, doc_id="DOC-CASELIB", source=case.source,
                section=f"案例{case.case_id.split('-')[1]}", content=text,
                metadata={"strategy": "anchor", "category": case.category,
                          "fault_code": case.fault_code, "case_id": case.case_id},
                entity_id=case.fault_code or case.case_id,
            ))
        return chunks

    def chunk_document(self, doc: Document) -> List[Chunk]:
        """普通文档按标题切段，并对长表格做「表头+单行」拆分。"""
        chunks = []
        for i, (title, body) in enumerate(self._split_by_heading(doc.content)):
            if not body.strip():
                continue
            for j, (content, meta) in enumerate(split_table_units(title, body)):
                cid = f"AN-{doc.doc_id}-{i}-{j}-{stable_hash(content)}"
                chunks.append(Chunk(
                    chunk_id=cid, doc_id=doc.doc_id, source=doc.source,
                    section=title, content=content,
                    metadata={"strategy": "anchor", "category": doc.category, **meta},
                ))
        return chunks

    def chunk_all(self) -> List[Chunk]:
        """对全部 KB 文档执行锚点切块；案例库单独处理避免重复。"""
        chunks = self.chunk_case_library()
        loader = KbLoader()
        for doc in loader.load():
            if doc.source.endswith("50个故障案例库.md"):
                continue
            chunks.extend(self.chunk_document(doc))
        return chunks


class ParentChildBuilder:
    """Parent-Child 分层切块。

    Parent 保留完整上下文（如整节/整案例），Child 是细粒度切片用于
    精确召回；命中 Child 后回溯到 Parent 补全上下文，缓解「召回对但
    上下文不足」的问题。
    """

    def __init__(self, child_size: Optional[int] = None, parent_size: Optional[int] = None) -> None:
        cfg = get_settings()
        self.child_size = child_size or cfg.child_chunk_size
        self.parent_size = parent_size or cfg.parent_chunk_size

    def build(self, parent_chunks: List[Chunk]) -> List[Chunk]:
        """以 Parent 为骨架生成 Child，Parent 也一并返回（parent_id=None）。"""
        result: List[Chunk] = []
        for parent in parent_chunks:
            # Parent 过长时再按 parent_size 归并，否则直接作为上下文单元
            parent_text = parent.content
            parent_id = parent.chunk_id
            result.append(Chunk(
                chunk_id=f"PA-{parent_id}",
                doc_id=parent.doc_id, source=parent.source,
                section=parent.section, content=parent_text,
                metadata={**parent.metadata, "level": "parent"},
                entity_id=parent.entity_id,
            ))
            # 生成 Child：按句子聚合到 child_size
            sentences = re.split(r"(?<=[。；\n])", parent_text)
            buf = ""
            idx = 0
            for sent in sentences:
                if len(buf) + len(sent) > self.child_size and buf:
                    result.append(self._make_child(parent, buf, idx))
                    idx += 1
                    buf = sent
                else:
                    buf += sent
            if buf.strip():
                result.append(self._make_child(parent, buf, idx))
        return result

    def _make_child(self, parent: Chunk, text: str, idx: int) -> Chunk:
        """构造单个 Child Chunk，挂接 parent_id 以便回溯。"""
        return Chunk(
            chunk_id=f"CH-{parent.chunk_id}-{idx}-{stable_hash(text)}",
            doc_id=parent.doc_id, source=parent.source, section=parent.section,
            content=text, parent_id=f"PA-{parent.chunk_id}",
            metadata={**parent.metadata, "level": "child"},
            entity_id=parent.entity_id,
        )
