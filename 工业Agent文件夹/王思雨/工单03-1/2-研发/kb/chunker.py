"""分块器（工单03-1 任务4 + 工单02 基线）。

三种策略，须用同一组测试问题对比 Hit@3：
  - fixed      : 通用固定字符切块 RecursiveCharacterTextSplitter(500,50) —— 工单02 MVP 基线（故意保留表格切碎缺陷）
  - anchor     : 工业语义锚点分块 —— 按设备/系统/案例/安全规程锚点，表格与 LOTO 安全框保持完整
  - parent_child : Parent-Child 分层（Child 精确召回 / Parent 上下文补全）

Chunk 元数据必须包含 memory_type=long_term 与 entity_id（设备/部件/故障码），供 03-3 记忆检索按实体过滤。
写入幂等（chunk_id + 版本号去重）。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from industrial_diag.utils.hashing import sha256_hex

FAULT_CODE_RE = re.compile(r"\b(ERR\d{2}|SF|BF|F\d{5}|A\.\d{3}|OC|OV|UV|OL)\b", re.I)
COMPONENT_RE = re.compile(r"\b(KM\d+|QF\d+|FR\d+|U\d+|IGBT|PLC|ET200|PROFINET|PROFIBUS|PT100)\b", re.I)
SPARE_RE = re.compile(r"\b(SP-[A-Z0-9-]+|FF\d+R\d+KE\d)\b")
DEVICE_RE = re.compile(r"(变频器|电机|接触器|PLC|伺服|编码器|传感器|断路器|变压器)")


@dataclass
class Chunk:
    chunk_id: str
    text: str
    source_file: str
    category: str
    section: str               # 章节/案例号，如 "案例 14"
    heading_path: list[str]
    page: int
    strategy: str
    parent_id: str | None
    memory_type: str          # long_term
    entity_id: str            # 设备/部件/故障码
    fault_codes: list[str]
    components: list[str]
    spares: list[str]
    char_length: int
    version: str = "v1"
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _entities(text: str) -> tuple[list[str], list[str], list[str], str]:
    codes = sorted(set(m.group(0).upper() for m in FAULT_CODE_RE.finditer(text)))
    comps = sorted(set(m.group(0).upper() for m in COMPONENT_RE.finditer(text)))
    spares = sorted(set(m.group(0) for m in SPARE_RE.finditer(text)))
    dev = DEVICE_RE.search(text)
    primary = codes[0] if codes else (comps[0] if comps else (dev.group(1) if dev else "GENERAL"))
    return codes, comps, spares, primary


def _section_of(heading_path: list[str]) -> str:
    for h in reversed(heading_path):
        if h and ("案例" in h or "故障" in h or "规程" in h or "表" in h):
            return h
    return heading_path[-1] if heading_path else "前言"


def _make_chunk(text: str, block: Any, strategy: str, parent_id: str | None, version: str = "v1") -> Chunk:
    codes, comps, spares, primary = _entities(text)
    heading_path = block.heading_path if hasattr(block, "heading_path") else []
    src = block.source_file if hasattr(block, "source_file") else ""
    cat = block.category if hasattr(block, "category") else ""
    page = block.page if hasattr(block, "page") else 1
    cid = sha256_hex(src, strategy, text, parent_id or "", version, length=16)
    return Chunk(
        chunk_id=cid, text=text, source_file=src, category=cat,
        section=_section_of(heading_path), heading_path=list(heading_path), page=page,
        strategy=strategy, parent_id=parent_id, memory_type="long_term",
        entity_id=primary, fault_codes=codes, components=comps, spares=spares,
        char_length=len(text), version=version,
    )


# ---------- 固定切块（工单02 基线）----------
def _split_recursive(text: str, size: int, overlap: int, separators: list[str]) -> list[str]:
    """通用 RecursiveCharacterTextSplitter 等价实现：可能切开表格（用于复现基线缺陷）。"""
    if len(text) <= size:
        return [text]
    for sep in separators:
        if sep in text:
            parts = text.split(sep)
            out: list[str] = []
            cur = ""
            for p in parts:
                piece = (cur + sep + p) if cur else p
                if len(piece) <= size:
                    cur = piece
                else:
                    if cur:
                        out.append(cur)
                    if len(p) > size:
                        out.extend(_split_recursive(p, size, overlap, separators[1:]))
                    else:
                        cur = p
            if cur:
                out.append(cur)
            # 合并过短片段
            merged: list[str] = []
            for c in out:
                if merged and len(merged[-1]) + len(c) < size:
                    merged[-1] = merged[-1] + sep + c
                else:
                    merged.append(c)
            return merged
    # 无分隔符：硬切
    return [text[i:i + size] for i in range(0, len(text), size - overlap)]


def chunk_fixed(blocks: list, size: int = 500, overlap: int = 50,
                separators: list[str] | None = None) -> list[Chunk]:
    seps = separators or ["\n\n", "\n", " ", ""]
    chunks: list[Chunk] = []
    for b in blocks:
        for piece in _split_recursive(b.content, size, overlap, seps):
            if piece.strip():
                chunks.append(_make_chunk(piece, b, "fixed", None))
    return chunks


# ---------- 锚点分块（工单03-1）----------
def chunk_anchor(blocks: list, max_size: int = 1200) -> list[Chunk]:
    """按 heading_path 聚合：同一案例/规程下的块合并，表格整体保留，LOTO 与维修步骤不分离。"""
    groups: dict[tuple, list] = {}
    order: list[tuple] = []
    for b in blocks:
        # 以最末两级标题作为锚点（如 ['第二类：PLC 故障', '案例 11...']）
        key = tuple(b.heading_path[-2:]) if len(b.heading_path) >= 2 else tuple(b.heading_path)
        if not key:
            key = (b.source_file,)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(b)
    chunks: list[Chunk] = []
    for key in order:
        grp = groups[key]
        text = "\n\n".join(b.content for b in grp if b.content.strip())
        if not text.strip():
            continue
        # 超长组按子块边界二次切（仍不拆表格单元）
        if len(text) <= max_size:
            chunks.append(_make_chunk(text, grp[0], "anchor", None))
        else:
            buf = ""
            for b in grp:
                piece = b.content
                if buf and len(buf) + len(piece) > max_size:
                    chunks.append(_make_chunk(buf, grp[0], "anchor", None))
                    buf = piece
                else:
                    buf = (buf + "\n\n" + piece) if buf else piece
            if buf.strip():
                chunks.append(_make_chunk(buf, grp[0], "anchor", None))
    return chunks


# ---------- Parent-Child 分层 ----------
def chunk_parent_child(anchor_blocks: list[Chunk], child_size: int = 300) -> tuple[list[Chunk], list[Chunk]]:
    """以 anchor chunk 为 Parent；按句子/行切成 Child，Child 用于精确召回、Parent 用于补全。"""
    parents: list[Chunk] = []
    children: list[Chunk] = []
    for p in anchor_blocks:
        parent_id = p.chunk_id
        parents.append(p)
        # 按换行与句子切 child
        segs = re.split(r"(?<=[。！？；\n])", p.text)
        buf = ""
        for s in segs:
            if not s.strip():
                continue
            if buf and len(buf) + len(s) > child_size:
                c = _make_chunk(buf, p, "child", parent_id)
                c.section = p.section
                children.append(c)
                buf = s
            else:
                buf += s
        if buf.strip():
            c = _make_chunk(buf, p, "child", parent_id)
            c.section = p.section
            children.append(c)
    return parents, children


def build_chunks(blocks: list, strategy: str = "anchor") -> list[Chunk]:
    if strategy == "fixed":
        return chunk_fixed(blocks)
    if strategy == "parent_child":
        anchor = chunk_anchor(blocks)
        parents, children = chunk_parent_child(anchor)
        return parents + children
    return chunk_anchor(blocks)


def chunks_to_dicts(chunks: list[Chunk]) -> list[dict]:
    return [c.to_dict() for c in chunks]
