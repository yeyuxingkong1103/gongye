"""检索底座：文档加载、固定切块/锚点切块/Parent-Child、字符哈希 embedding、BM25、RRF。
说明：无本地 embedding 模型（Ollama 未运行），用确定性字符哈希向量替代，
在文档中明确标注为降级实现；检索算法（BM25/RRF/切块）为真实实现。"""
from __future__ import annotations
import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .config import KB


@dataclass
class Chunk:
    chunk_id: str
    doc: str
    section: str
    text: str
    chars: int = 0
    parent_id: str | None = None
    meta: dict = field(default_factory=dict)

    def __post_init__(self):
        self.chars = len(self.text)


def load_docs(kb: Path = KB) -> list[dict]:
    out = []
    for p in sorted(kb.rglob("*.md")):
        rel = str(p.relative_to(kb)).replace("\\", "/")
        if rel.startswith(("README", "resume/", "docs/", "tools/", ".github")):
            continue
        out.append({"doc": rel, "text": p.read_text(encoding="utf-8")})
    return out


def fixed_chunks(text: str, doc: str, size: int = 500, overlap: int = 50) -> list[Chunk]:
    """工单02 基线：无语义固定切块。"""
    out = []
    step = size - overlap
    for i, start in enumerate(range(0, len(text), step)):
        seg = text[start:start + size]
        if not seg.strip():
            continue
        out.append(Chunk(chunk_id=f"{doc}#fixed-{i}", doc=doc, section="",
                         text=seg, meta={"strategy": "fixed", "start": start}))
    return out


def anchor_chunks(text: str, doc: str) -> list[Chunk]:
    """工单03-1：按标题/表格/案例/红线锚点切块，保持表格与 LOTO 完整。"""
    lines = text.splitlines()
    blocks: list[tuple[str, str]] = []
    cur_title, cur = "", []
    for line in lines:
        if re.match(r"^#{1,6}\s", line):
            if cur:
                blocks.append((cur_title, "\n".join(cur)))
            cur_title, cur = line.strip().lstrip("# ").strip(), [line]
        elif line.strip().startswith("|") and cur and not cur[-1].strip().startswith("|"):
            # 表格开始：整段表格不拆
            tbl = [line]
            idx = lines.index(line) + 1
            # 用局部游标不安全，改为在下方统一处理
            cur.append(line)
        else:
            cur.append(line)
    if cur:
        blocks.append((cur_title, "\n".join(cur)))
    # 二次处理：把长块按表格行边界再切，保证表头跟随
    out = []
    for section, body in blocks:
        if len(body) <= 900:
            out.append(Chunk(chunk_id=f"{doc}#anchor-{len(out)}", doc=doc,
                             section=section, text=body, meta={"strategy": "anchor"}))
            continue
        sub, buf, header = [], [], ""
        for line in body.splitlines():
            if line.strip().startswith("|"):
                if not header:
                    header = line
                if len("\n".join(buf)) > 700 and buf:
                    sub.append("\n".join(buf)); buf = [header] if header else []
            else:
                header = ""
            buf.append(line)
            if len("\n".join(buf)) > 900:
                sub.append("\n".join(buf)); buf = []
        if buf:
            sub.append("\n".join(buf))
        for j, s in enumerate(sub):
            out.append(Chunk(chunk_id=f"{doc}#anchor-{len(out)}", doc=doc,
                             section=section, text=s, meta={"strategy": "anchor", "part": j}))
    return out


def parent_child_chunks(text: str, doc: str) -> list[Chunk]:
    """Parent-Child：child 用锚点小块，parent 为所属 section 全文。"""
    parents = anchor_chunks(text, doc)
    out = []
    for p in parents:
        out.append(Chunk(chunk_id=p.chunk_id + "-P", doc=doc, section=p.section,
                         text=p.text, meta={"strategy": "parent", "memory_type": "long_term"}))
        if len(p.text) <= 350:
            out.append(Chunk(chunk_id=p.chunk_id + "-C", doc=doc, section=p.section,
                             text=p.text, parent_id=p.chunk_id + "-P",
                             meta={"strategy": "child", "memory_type": "long_term"}))
        else:
            half = len(p.text) // 2
            for j, seg in enumerate((p.text[:half], p.text[half:])):
                out.append(Chunk(chunk_id=f"{p.chunk_id}-C{j}", doc=doc, section=p.section,
                                 text=seg, parent_id=p.chunk_id + "-P",
                                 meta={"strategy": "child", "memory_type": "long_term", "part": j}))
    return out


def hash_embed(text: str, dim: int = 256) -> list[float]:
    """可插拔 embedding：USE_BGE_EMBED=1 时用本地 bge 语义向量，否则字符 hash 降级。
    所有调用方签名不变。见 common/embed.py。"""
    from .embed import embed
    return embed(text, dim)


def cosine(a: list[float], b: list[float]) -> float:
    return round(sum(x * y for x, y in zip(a, b)), 6)


def dense_search(query: str, chunks: list[Chunk], top_k: int = 20) -> list[tuple[Chunk, float]]:
    q = hash_embed(query)
    scored = [(c, cosine(q, hash_embed(c.text))) for c in chunks]
    return sorted(scored, key=lambda x: -x[1])[:top_k]


def _tokenize(s: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]", s.lower())


class BM25:
    """真实 BM25 实现（k1=1.5, b=0.75），对故障码/元器件精确词加权。"""
    def __init__(self, chunks: Iterable[Chunk]):
        self.docs = list(chunks)
        self.tfs = [Counter(_tokenize(c.text)) for c in self.docs]
        self.lens = [len(t) for t in self.tfs]
        self.avgdl = sum(self.lens) / max(1, len(self.lens))
        self.df: Counter = Counter()
        for tf in self.tfs:
            self.df.update(set(tf))
        self.N = len(self.docs)
        self.exact_boost = {"err04", "err02", "km1", "qf2", "igbt", "bf"}

    def score(self, q: str, i: int) -> float:
        tf, dl = self.tfs[i], self.lens[i]
        s = 0.0
        for tok in set(_tokenize(q)):
            if tok not in tf:
                continue
            n = self.df[tok]
            idf = math.log(1 + (self.N - n + 0.5) / (n + 0.5))
            w = 1.5 if tok in self.exact_boost else 1.0
            s += w * idf * (tf[tok] * 2.5) / (tf[tok] + 1.5 * (1 - 0.75 + 0.75 * dl / max(1, self.avgdl)))
        return round(s, 6)

    def search(self, q: str, top_k: int = 20) -> list[tuple[Chunk, float]]:
        scored = [(self.docs[i], self.score(q, i)) for i in range(self.N)]
        return [(c, s) for c, s in sorted(scored, key=lambda x: -x[1])[:top_k] if s > 0]


def rrf(rankings: list[list[tuple[Chunk, float]]], k: int = 60) -> list[tuple[Chunk, float]]:
    """Reciprocal Rank Fusion，多路上排名融合。"""
    scores: dict[str, float] = {}
    objs: dict[str, Chunk] = {}
    for ranking in rankings:
        for rank, (c, _) in enumerate(ranking, start=1):
            scores[c.chunk_id] = scores.get(c.chunk_id, 0.0) + 1.0 / (k + rank)
            objs[c.chunk_id] = c
    return [(objs[cid], round(s, 6)) for cid, s in sorted(scores.items(), key=lambda x: -x[1])]
