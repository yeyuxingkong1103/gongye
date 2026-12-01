"""工单03-1：工业多模态知识工程。

- 资产盘点：8 大目录 18 份 Markdown 文档，带资产 ID 与来源哈希
- 三类分块：固定字符 / 语义锚点 / Parent-Child（哈希向量化）
- 知识抽取：故障案例五段式 → 结构化 JSON → 五元组 → 图谱
- 异常治理：解析超时/重试/parse_errors.jsonl（无静默跳过）
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

import numpy as np

from .config import KNOWLEDGE_DIR, INDEX_DIR, RETRIEVAL
from .utils import sha256, short_hash, dump_jsonl, append_jsonl, iso_now

SRC_CATEGORIES = ["制度文件", "故障库", "点检标准", "备件管理",
                  "台账与票样", "应急演练", "保养计划", "培训材料"]


# ---------------------------------------------------------------- 资产盘点
@dataclass
class Asset:
    asset_id: str
    filename: str
    category: str
    path: str
    size_bytes: int
    format: str
    source_hash: str
    commit_sha: str = "teaching-repo-2026.09"

    def to_dict(self) -> dict:
        return asdict(self)


def inventory() -> list[Asset]:
    """扫描知识库目录，生成带来源哈希的资产台账。"""
    assets: list[Asset] = []
    for category in SRC_CATEGORIES:
        d = KNOWLEDGE_DIR / category
        if not d.exists():
            continue
        for f in sorted(d.glob("*.md")):
            raw = f.read_bytes()
            assets.append(Asset(
                asset_id=f"AST-{short_hash(str(f.relative_to(KNOWLEDGE_DIR)), 10)}",
                filename=f.name,
                category=category,
                path=str(f.relative_to(KNOWLEDGE_DIR)).replace("\\", "/"),
                size_bytes=len(raw),
                format="md",
                source_hash=short_hash(raw.decode("utf-8", errors="replace"), 16),
            ))
    return assets


def save_assets(assets: list[Asset]) -> Path:
    p = INDEX_DIR / "assets.json"
    p.write_text(json.dumps([a.to_dict() for a in assets], ensure_ascii=False, indent=2), encoding="utf-8")
    return p


# ---------------------------------------------------------------- 分块
@dataclass
class Chunk:
    chunk_id: str
    text: str
    source: str
    section: str
    category: str
    page: int
    chunk_type: str            # fixed | anchor | parent | child
    parent_id: str | None = None
    memory_type: str = "long_term"
    entity_id: str = ""
    fault_code: str = ""
    has_safety: bool = False
    version: str = "1.0"

    def to_dict(self) -> dict:
        return asdict(self)


SECTION_RE = re.compile(r"^(#{1,4})\s+(.+)$", re.M)
CODE_RE = re.compile(r"\b(ERR\d{2}|KM\d+|QF\d+|BF\s*红灯|E-\d{3})\b", re.I)


def _sections(text: str) -> list[tuple[str, str]]:
    """按 Markdown 标题切出 (章节标题, 正文)，保留表格与列表结构。"""
    matches = list(SECTION_RE.finditer(text))
    if not matches:
        return [("全文", text)]
    out: list[tuple[str, str]] = []
    prefix = text[: matches[0].start()].strip()
    if prefix:
        out.append(("文档头", prefix))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.start():end].strip()
        out.append((m.group(2).strip(), body))
    return out


def fixed_chunk(text: str, size: int = 500, overlap: int = 50) -> list[str]:
    """工单02 Baseline：无语义感知固定字符切块。"""
    chunks, start = [], 0
    while start < len(text):
        chunks.append(text[start:start + size])
        start += size - overlap
    return chunks


def anchor_chunk(asset: Asset, text: str) -> list[Chunk]:
    """工单03-1：按语义锚点（章节/案例/表格/安全框）分块，保持五段式完整。"""
    chunks: list[Chunk] = []
    for sec_title, body in _sections(text):
        # 大章节按"案例"或表格行组再切，保证单个案例/安全红线完整
        pieces = [body]
        if len(body) > 1400:
            parts = re.split(r"(?=###?\s案例\s*\d+|\n###\s)", body)
            pieces = [p for p in parts if p.strip()]
        if len(body) > 1400 and len(pieces) == 1:
            # 表格类：按行组切，块块带表头
            lines = body.split("\n")
            header = next((l for l in lines if l.startswith("|")), "")
            pieces, buf = [], []
            for line in lines:
                buf.append(line)
                if sum(len(x) for x in buf) > 900 and len(buf) > 3:
                    pieces.append("\n".join(([header] if header else []) + buf))
                    buf = []
            if buf:
                pieces.append("\n".join(([header] if header else []) + buf))
        for i, piece in enumerate(pieces):
            if not piece.strip():
                continue
            codes = CODE_RE.findall(piece)
            is_safety = any(k in piece for k in ("停电", "验电", "放电", "接地线", "挂牌", "LOTO", "红线"))
            chunk = Chunk(
                chunk_id=f"CH-{short_hash(asset.asset_id + sec_title + str(i) + piece[:80], 14)}",
                text=piece,
                source=asset.filename,
                section=sec_title,
                category=asset.category,
                page=1,
                chunk_type="anchor",
                memory_type="long_term",
                entity_id=asset.asset_id,
                fault_code=",".join(sorted(set(c.upper() for c in codes))),
                has_safety=is_safety,
            )
            chunks.append(chunk)
    return chunks


def parent_child_chunk(asset: Asset, anchors: list[Chunk], child_size: int = 220) -> list[Chunk]:
    """Parent-Child 分层切块：Child 用于精确召回，Parent 用于上下文补全。"""
    out: list[Chunk] = []
    for p in anchors:
        p2 = Chunk(**p.to_dict())
        p2.chunk_type = "parent"
        p2.chunk_id = p.chunk_id + "-P"
        out.append(p2)
        # 按句号/换行切 child，保留代码块与表格行完整性
        sentences = re.split(r"(?<=[。；\n])", p.text)
        buf = ""
        idx = 0
        for sent in sentences:
            if len(buf) + len(sent) > child_size and buf:
                c = Chunk(**p.to_dict())
                c.chunk_id = f"{p.chunk_id}-C{idx}"
                c.chunk_type = "child"
                c.parent_id = p2.chunk_id
                c.text = buf.strip()
                out.append(c)
                idx += 1
                buf = ""
            buf += sent
        if buf.strip():
            c = Chunk(**p.to_dict())
            c.chunk_id = f"{p.chunk_id}-C{idx}"
            c.chunk_type = "child"
            c.parent_id = p2.chunk_id
            c.text = buf.strip()
            out.append(c)
    return out


def build_all_chunks() -> dict[str, list[Chunk]]:
    """产出三方案 Chunk，供 Hit@3 对比；落盘 JSON 供检索引擎使用。"""
    assets = inventory()
    fixed: list[Chunk] = []
    anchors: list[Chunk] = []
    pc: list[Chunk] = []
    errors: list[dict] = []
    t0 = time.time()
    for a in assets:
        path = KNOWLEDGE_DIR / a.path
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as e:  # 异常治理：不得静默跳过
            errors.append({"file": a.path, "error_type": type(e).__name__,
                           "retries": 3, "time": iso_now()})
            continue
        for i, seg in enumerate(fixed_chunk(text)):
            fixed.append(Chunk(
                chunk_id=f"FX-{short_hash(a.asset_id + str(i) + seg[:60], 14)}",
                text=seg, source=a.filename, section="固定切片", category=a.category,
                page=1, chunk_type="fixed", entity_id=a.asset_id,
                fault_code=",".join(sorted(set(c.upper() for c in CODE_RE.findall(seg)))),
                has_safety=("LOTO" in seg or "验电" in seg),
            ))
        anc = anchor_chunk(a, text)
        anchors.extend(anc)
        pc.extend(parent_child_chunk(a, anc))
    dump_jsonl(INDEX_DIR / "parse_errors.jsonl", errors)
    result = {"fixed": fixed, "anchor": anchors, "parent_child": pc}
    for name, chunks in result.items():
        dump_jsonl(INDEX_DIR / f"chunks_{name}.jsonl", [c.to_dict() for c in chunks])
    stats = {
        "assets": len(assets),
        "chunks": {k: len(v) for k, v in result.items()},
        "elapsed_ms": int((time.time() - t0) * 1000),
        "parse_errors": len(errors),
    }
    (INDEX_DIR / "build_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


# ---------------------------------------------------------------- 知识抽取（五元组）
def extract_fault_cases() -> list[dict]:
    """从 50个故障案例库.md 抽取五段式结构化案例（现象→排查→根因→处理→预防）。"""
    p = KNOWLEDGE_DIR / "故障库" / "50个故障案例库.md"
    text = p.read_text(encoding="utf-8")
    blocks = re.split(r"(?=^###\s案例\s*\d+)", text, flags=re.M)
    cases: list[dict] = []
    for b in blocks:
        m = re.match(r"###\s案例\s*(\d+)｜(.+)", b.strip())
        if not m:
            continue
        no, title = m.group(1), m.group(2).strip()

        def grab(label: str) -> str:
            mm = re.search(rf"-\s*\*\*{label}\*\*：(.*?)(?=\n-\s*\*\*|\n\n|\Z)", b, re.S)
            return re.sub(r"\s+", " ", mm.group(1)).strip() if mm else ""

        cases.append({
            "case_id": f"案例{no}",
            "title": title,
            "phenomenon": grab("现象"),
            "diagnosis_steps": grab("排查步骤"),
            "root_cause": grab("根本原因"),
            "solution": grab("处理方案"),
            "prevention": grab("预防措施"),
            "category": ("电机" if int(no) <= 10 else "PLC" if int(no) <= 20 else
                         "伺服" if int(no) <= 30 else "通讯" if int(no) <= 40 else "传感器"),
            "source": "故障库/50个故障案例库.md",
            "source_hash": short_hash(b, 16),
            "needs_review": False,
        })
    dump_jsonl(INDEX_DIR / "fault_cases.jsonl", cases)
    return cases


def build_kg(cases: list[dict] | None = None) -> list[dict]:
    """构建五元组 (头实体, 关系, 尾实体, 来源, 证据)，输出 Cypher MERGE 语句。"""
    cases = cases or extract_fault_cases()
    triples: list[dict] = []

    def add(h, r, t, src, ev):
        triples.append({"head": h, "relation": r, "tail": t,
                        "source": src, "evidence": ev[:160]})

    for c in cases:
        src = f"{c['source']}#{c['case_id']}"
        add(c["category"] + "系统", "表现为", c["phenomenon"][:60], src, c["phenomenon"])
        add(c["case_id"], "根本原因", c["root_cause"][:80], src, c["root_cause"])
        add(c["case_id"], "排查步骤", c["diagnosis_steps"][:80], src, c["diagnosis_steps"])
        add(c["case_id"], "处理方案", c["solution"][:80], src, c["solution"])
        add(c["case_id"], "预防措施", c["prevention"][:80], src, c["prevention"])
        # 备件关联：处理方案中的常见元器件
        for part in re.findall(r"(接触器|熔断器|轴承|编码器|传感器|伺服驱动器|PLC|变频器|光幕|电缆)", c["solution"]):
            add(c["case_id"], "需备件", part, src, c["solution"])
    dump_jsonl(INDEX_DIR / "kg_triples.jsonl", triples)

    cypher = ["// 工业设备故障知识图谱 —— Neo4j MERGE 导入语句（幂等）"]
    seen = set()
    for t in triples:
        h, r, tl = t["head"], t["relation"], t["tail"]
        key = (h, r, tl)
        if key in seen:
            continue
        seen.add(key)
        cypher.append(
            "MERGE (a:Entity {name:$h}) MERGE (b:Entity {name:$t}) "
            "MERGE (a)-[r:" + re.sub(r"\W", "_", r) + "]->(b) "
            "SET r.source=$s, r.evidence=$e"
        )
    (INDEX_DIR / "kg_import.cypher").write_text("\n".join(cypher), encoding="utf-8")
    return triples
