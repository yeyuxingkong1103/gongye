# -*- coding: utf-8 -*-
"""
工业语义分块模块（对应工单 03-1 任务 4）
------------------------------------------
实现三种分块策略，用于"固定切块 / 语义锚点 / Parent-Child"三方案 Hit@3 对比：
1. FixedChunker      : 500 字固定窗口 + 50 字重叠（复现工单 02 基线缺陷）。
2. AnchorChunker     : 以文档章节、故障案例、表格、安全条款为锚点切分，保持 LOTO 与步骤完整。
3. ParentChildChunker: 以锚点块为 Parent，内部再切 240 字 Child，用于精确召回 + 上下文补全。

每个 Chunk 带唯一 ID、来源章节、元器件、故障码、memory_type=long_term 与 entity_id 等元数据，
可直接写入 Milvus/Qdrant，并供 03-3 Agent 按实体过滤记忆。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from app.core.config import get_settings
from app.knowledge.parser import COMPONENT_PATTERN, ParsedSection

# 工业语义锚点：出现这些标题关键词时视为独立知识单元，不跨锚点合并
ANCHOR_KEYWORDS = ("案例", "红线", "点检", "备件", "台账", "预案", "演练", "规程",
                   "制度", "保养", "培训", "故障", "接线", "原理图", "作业票")
SAFETY_PATTERN = re.compile(r"(LOTO|停电|验电|放电|接地|挂牌|上锁|高压|触电|安全)")
FAULT_CODE_PATTERN = re.compile(r"\b(ERR\d{2}|BF|SF/ERR|KM\d{1,3}|QF\d{1,3}|FR\d{1,3}|SP-[A-Z0-9-]+)\b")
DEVICE_PATTERN = re.compile(r"(变频器|伺服|PLC|电机|接触器|断路器|编码器|传感器|交换机|变压器|门机)")


def _sha(text: str, length: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


@dataclass
class Chunk:
    """统一知识切片对象。"""

    chunk_id: str
    parent_id: Optional[str]
    doc_name: str
    category: str
    heading: str
    content: str
    chunk_type: str                 # fixed / anchor / parent / child
    strategy: str                   # fixed / anchor / parent_child
    char_len: int
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunk_id": self.chunk_id, "parent_id": self.parent_id,
            "doc_name": self.doc_name, "category": self.category,
            "heading": self.heading, "content": self.content,
            "chunk_type": self.chunk_type, "strategy": self.strategy,
            "char_len": self.char_len, "metadata": self.metadata,
        }


class MetadataTagger:
    """为切片生成工业元数据：设备类型、故障码、元器件、安全标记、实体 ID。"""

    @staticmethod
    def build(section: ParsedSection, chunk_text: str, version: str = "v1.0") -> Dict[str, Any]:
        components = sorted(set(COMPONENT_PATTERN.findall(chunk_text)))
        fault_codes = sorted(set(FAULT_CODE_PATTERN.findall(chunk_text)))
        devices = sorted(set(DEVICE_PATTERN.findall(chunk_text)))
        has_safety = bool(SAFETY_PATTERN.search(chunk_text))
        entity_id = devices[0] if devices else (components[0] if components else section.doc_name)
        return {
            "source_doc": section.doc_name,
            "section": section.heading,
            "source_path": section.doc_name,
            "page": 1,
            "line_start": section.line_start,
            "line_end": section.line_end,
            "device_type": devices,
            "fault_codes": fault_codes,
            "components": components,
            "has_safety": has_safety,
            "table_count": len(section.tables),
            "memory_type": "long_term",
            "entity_id": entity_id,
            "knowledge_version": version,
            "evidence_type": "KNOWLEDGE",
        }


class FixedChunker:
    """工单 02 基线：固定字符窗口，故意保留"表格被拦腰切断"的缺陷。"""

    def __init__(self, chunk_size: int = 500, overlap: int = 50) -> None:
        self.chunk_size = chunk_size
        self.overlap = overlap

    def split(self, section: ParsedSection) -> List[Chunk]:
        text = f"{section.heading}\n{section.content}"
        chunks: List[Chunk] = []
        start = 0
        index = 0
        while start < len(text):
            piece = text[start:start + self.chunk_size]
            cid = f"FIX-{_sha(f'{section.doc_name}-{section.heading}-{index}')}"
            chunks.append(Chunk(
                chunk_id=cid, parent_id=None, doc_name=section.doc_name,
                category=section.category, heading=section.heading, content=piece,
                chunk_type="fixed", strategy="fixed", char_len=len(piece),
                metadata=MetadataTagger.build(section, piece),
            ))
            index += 1
            start += max(1, self.chunk_size - self.overlap)
        return chunks


class AnchorChunker:
    """工业语义锚点分块：标题段落为锚点，表格/安全步骤作为不可分割原子块。"""

    def __init__(self, max_chars: int = 1200, min_chars: int = 60) -> None:
        self.max_chars = max_chars
        self.min_chars = min_chars

    def split(self, section: ParsedSection) -> List[Chunk]:
        blocks = self._semantic_blocks(section)
        chunks: List[Chunk] = []
        buffer: List[str] = []
        buffer_len = 0
        index = 0

        def flush() -> None:
            nonlocal buffer, buffer_len, index
            content = "\n".join(buffer).strip()
            if len(content) < self.min_chars and chunks:
                # 过短片段并入上一块，避免语义碎片
                prev = chunks[-1]
                prev.content = (prev.content + "\n" + content).strip()
                prev.char_len = len(prev.content)
                prev.metadata = MetadataTagger.build(section, prev.content)
                buffer, buffer_len = [], 0
                return
            if not content:
                return
            cid = f"ANC-{_sha(f'{section.doc_name}-{section.heading}-{index}')}"
            chunks.append(Chunk(
                chunk_id=cid, parent_id=None, doc_name=section.doc_name,
                category=section.category, heading=section.heading, content=content,
                chunk_type="anchor", strategy="anchor", char_len=len(content),
                metadata=MetadataTagger.build(section, content),
            ))
            buffer, buffer_len = [], 0
            index += 1

        for block in blocks:
            if buffer_len + len(block) > self.max_chars and buffer:
                flush()
            buffer.append(block)
            buffer_len += len(block)
        flush()
        return chunks

    def _semantic_blocks(self, section: ParsedSection) -> List[str]:
        """
        把章节内容拆成语义原子块：
        - Markdown 表格整体作为一个原子块（含表头）；
        - 以"①/1./步骤/现象/根因/处理/预防"开头的行组合为一个逻辑块；
        - 其余按空行分段。
        """
        lines = section.content.splitlines()
        blocks: List[str] = []
        table_buf: List[str] = []
        step_buf: List[str] = []

        def flush_step() -> None:
            nonlocal step_buf
            if step_buf:
                blocks.append("\n".join(step_buf).strip())
                step_buf = []

        for line in lines:
            stripped = line.strip()
            if stripped.startswith("|"):
                flush_step()
                table_buf.append(line)
                continue
            if table_buf:
                blocks.append("\n".join(table_buf))
                table_buf = []
            if not stripped:
                flush_step()
                continue
            is_step = bool(re.match(r"^([①-⑩]|\d+[.、]|[-*]\s|\*\*(现象|排查步骤|根本原因|处理方案|预防措施))", stripped))
            if is_step and step_buf and len("\n".join(step_buf)) > 700:
                flush_step()
            step_buf.append(line)
        flush_step()
        if table_buf:
            blocks.append("\n".join(table_buf))
        return [b for b in blocks if b.strip()]


class ParentChildChunker:
    """Parent-Child 分层：Parent 保上下文，Child 做精确召回，Child 之间保留 LOTO 前缀。"""

    def __init__(self, child_size: int = 240, child_overlap: int = 40,
                 parent_max: int = 1500) -> None:
        self.child_size = child_size
        self.child_overlap = child_overlap
        self.parent_chunker = AnchorChunker(max_chars=parent_max)

    def split(self, section: ParsedSection) -> List[Chunk]:
        parents = self.parent_chunker.split(section)
        results: List[Chunk] = []
        for p_idx, parent in enumerate(parents):
            parent_parent_id = f"PAR-{_sha(f'{parent.chunk_id}-{p_idx}')}"
            parent.chunk_id = parent_parent_id
            parent.chunk_type = "parent"
            parent.strategy = "parent_child"
            parent.metadata = {**parent.metadata, "chunk_role": "parent", "parent_id": parent_parent_id}
            results.append(parent)
            # 若 parent 首段包含安全要求，则作为每个 child 的固定前缀，防止 LOTO 脱落
            safety_prefix = self._safety_prefix(parent.content)
            start = 0
            idx = 0
            while start < len(parent.content):
                piece = parent.content[start:start + self.child_size]
                body = (safety_prefix + "\n" + piece).strip() if safety_prefix else piece
                cid = f"CHD-{_sha(f'{parent_parent_id}-{idx}')}"
                results.append(Chunk(
                    chunk_id=cid, parent_id=parent_parent_id, doc_name=parent.doc_name,
                    category=parent.category, heading=parent.heading, content=body,
                    chunk_type="child", strategy="parent_child", char_len=len(body),
                    metadata={**MetadataTagger.build(section, body),
                              "chunk_role": "child", "parent_id": parent_parent_id},
                ))
                idx += 1
                start += max(1, self.child_size - self.child_overlap)
        return results

    @staticmethod
    def _safety_prefix(text: str) -> str:
        """提取安全前置句（LOTO/停电/验电等），用于 child 前缀。"""
        sentences = re.split(r"(?<=[。；;])", text)
        safety = [s.strip() for s in sentences if SAFETY_PATTERN.search(s)][:2]
        prefix = "".join(safety)
        return prefix[:220]


class ChunkPipeline:
    """分块流水线：一次生成三套策略切片，并输出对比统计。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.fixed = FixedChunker()
        self.anchor = AnchorChunker()
        self.parent_child = ParentChildChunker()

    def build(self, docs: List[Dict[str, Any]]) -> Dict[str, Any]:
        fixed_chunks: List[Chunk] = []
        anchor_chunks: List[Chunk] = []
        pc_chunks: List[Chunk] = []
        for doc in docs:
            for raw in doc["sections"]:
                section = ParsedSection(
                    doc_name=raw["doc_name"], category=raw["category"], heading=raw["heading"],
                    level=raw["level"], content=raw["content"], line_start=raw["line_start"],
                    line_end=raw["line_end"], tables=raw.get("tables", []),
                    components=raw.get("components", []), needs_review=raw.get("needs_review", False),
                )
                fixed_chunks.extend(self.fixed.split(section))
                anchor_chunks.extend(self.anchor.split(section))
                pc_chunks.extend(self.parent_child.split(section))
        stats = {
            "fixed": self._stats(fixed_chunks),
            "anchor": self._stats(anchor_chunks),
            "parent_child": self._stats(pc_chunks),
            "version": self.settings.retrieval_config_version,
        }
        return {
            "fixed": fixed_chunks, "anchor": anchor_chunks, "parent_child": pc_chunks,
            "stats": stats,
        }

    @staticmethod
    def _stats(chunks: List[Chunk]) -> Dict[str, Any]:
        if not chunks:
            return {"count": 0, "avg_len": 0, "safety_chunks": 0, "table_chunks": 0}
        lengths = [c.char_len for c in chunks]
        return {
            "count": len(chunks),
            "avg_len": round(sum(lengths) / len(lengths), 1),
            "max_len": max(lengths), "min_len": min(lengths),
            "safety_chunks": sum(1 for c in chunks if c.metadata.get("has_safety")),
            "table_chunks": sum(1 for c in chunks if c.metadata.get("table_count", 0) > 0),
            "with_fault_code": sum(1 for c in chunks if c.metadata.get("fault_codes")),
        }

    @staticmethod
    def dedupe(chunks: Iterable[Chunk]) -> List[Chunk]:
        """按 Chunk ID + 内容哈希去重，保证入库幂等。"""
        seen: Dict[str, Chunk] = {}
        for chunk in chunks:
            key = f"{chunk.chunk_id}:{_sha(chunk.content, 8)}"
            if key not in seen:
                seen[key] = chunk
        return list(seen.values())
