# -*- coding: utf-8 -*-
"""三种分块策略（工单03-1）：固定字符 / 工业语义锚点 / Parent-Child。

统一约定：
- 每个 chunk 的 meta 含 doc_name/section/source_hash/version/memory_type/entity_id；
- 语义锚点与 Parent-Child 在 chunk 头部附加《文档名》，提升跨文档路由准确率；
- 表格按行分组并重复表头，保证单行语义完整；LOTO/红线条款不拆分。
"""
import re
from .textutil import split_sections, parse_cases

LOTO_KEYS = ["LOTO", "停电", "验电", "放电", "接地", "挂牌", "上锁", "红线"]


def _cid(prefix, idx, doc_id=""):
    return f"{prefix}-{doc_id}-{idx:05d}"


def _prefix(doc):
    return f"《{doc['doc_name'].replace('.md', '')}》"


def _meta(doc, cid, section, body, strategy, extra=None):
    m = {"doc_name": doc["doc_name"], "rel_path": doc["rel_path"], "category": doc["category"],
         "section": section, "chunk_strategy": strategy, "source_hash": doc["source_hash"],
         "char_len": len(body), "memory_type": "long_term", "entity_id": doc["doc_id"],
         "version": 1, "safety_attached": any(k in body for k in LOTO_KEYS),
         "chunk_id": cid}
    if extra:
        m.update(extra)
    return m


def fixed_chunks(doc, size=500, overlap=50):
    """工单02 Baseline：RecursiveCharacterTextSplitter 等价实现（500/50）。"""
    text, out, i, n = doc["text"], [], 0, 0
    while i < len(text):
        piece = text[i:i + size]
        cid = _cid("FIX", n, doc["doc_id"])
        out.append({"chunk_id": cid, "text": piece, "meta": _meta(doc, cid, "", piece, "fixed")})
        i += size - overlap
        n += 1
    return out


def _split_table_section(head, content, max_rows=2, max_len=420):
    """表格按行分组并重复表头；非表格段落按空行聚合，超长再切。"""
    blocks, buf = [], []
    for ln in content.splitlines():
        if ln.strip().startswith("|"):
            buf.append(ln)
        else:
            if buf:
                blocks.append("\n".join(buf)); buf = []
            blocks.append(ln)
    if buf:
        blocks.append("\n".join(buf))
    out, cur = [], head
    for b in blocks:
        if b.startswith("|"):
            rows = b.splitlines()
            header = rows[:2] if len(rows) >= 2 else rows
            body = rows[2:] if len(rows) >= 2 else []
            for i in range(0, len(body), max_rows):
                piece = cur + "\n" + "\n".join(header + body[i:i + max_rows])
                if len(piece) > 100:
                    out.append(piece)
                cur = head
        else:
            if len(cur) + len(b) > max_len and len(cur) > len(head) + 25:
                out.append(cur); cur = head
            cur += "\n" + b
    if len(cur.strip()) > len(head) + 15:
        out.append(cur)
    return out


def anchor_chunks(doc):
    """工业语义锚点：按故障案例/设备/系统/安全规程整段切分，表格按行组保留表头。"""
    text = doc["text"]
    out, n = [], 0
    pre = _prefix(doc)
    cases = parse_cases(text) if doc["category"] == "故障库" else []
    if cases:
        for c in cases:
            head = f"### 案例 {c['case_no']:02d}｜{c['title']}"
            body = pre + head + "\n" + c["raw"]
            cid = _cid("ANC", n, doc["doc_id"])
            out.append({"chunk_id": cid, "text": body,
                        "meta": _meta(doc, cid, f"案例 {c['case_no']:02d}", body, "anchor")})
            n += 1
        return out
    for sec in split_sections(text):
        if not sec["content"] or sec["level"] == 0:
            continue
        head = pre + ("#" * sec["level"]) + " " + sec["title"]
        for body in _split_table_section(head, sec["content"]):
            if len(body.strip()) < len(head) + 15:
                continue
            cid = _cid("ANC", n, doc["doc_id"])
            out.append({"chunk_id": cid, "text": body,
                        "meta": _meta(doc, cid, sec["title"], body, "anchor")})
            n += 1
    return out


def parent_child_chunks(doc, child_size=260):
    """Parent 保留整节/整案例，Child 用于精确召回（260 字）。"""
    text = doc["text"]
    pre = _prefix(doc)
    parents = []
    if doc["category"] == "故障库":
        for c in parse_cases(text):
            head = f"### 案例 {c['case_no']:02d}｜{c['title']}"
            parents.append((head, pre + head + "\n" + c["raw"], f"案例 {c['case_no']:02d}"))
    else:
        for sec in split_sections(text):
            if not sec["content"] or sec["level"] == 0:
                continue
            head = ("#" * sec["level"]) + " " + sec["title"]
            parents.append((head, pre + head + "\n" + sec["content"], sec["title"]))
    out = []
    for pi, (head, body, sec) in enumerate(parents):
        pid = f"PAR-{doc['doc_id']}-{pi:04d}"
        pmeta = _meta(doc, pid, sec, body, "parent_child",
                      {"chunk_type": "parent", "parent_id": pid})
        out.append({"chunk_id": pid, "text": body, "meta": pmeta})
        for j in range(0, len(body), child_size):
            piece = body[j:j + child_size]
            cid = f"{pid}-C{j // child_size:02d}"
            cm = dict(pmeta, chunk_id=cid, chunk_type="child", parent_id=pid, char_len=len(piece))
            out.append({"chunk_id": cid, "text": piece, "meta": cm})
    return out
