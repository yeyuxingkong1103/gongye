# -*- coding: utf-8 -*-
"""文本工具：分词、Markdown 章节/案例解析、表格保护。"""
import re

try:
    import jieba
    jieba.setLogLevel(60)
    def tokenize(text):
        return [w for w in jieba.lcut(text) if w.strip() and not re.fullmatch(r"[\s\W_]+", w)]
except Exception:
    def tokenize(text):
        toks = re.findall(r"[\u4e00-\u9fa5]{2,}|[A-Za-z]{2,}\d*|\d+", text)
        return toks or text.split()

STOP = set("的了和与及或在是有为对把被将就也都而及其这那个一我们你们他们".split())


def tokens(text, drop_stop=False):
    ts = [t.lower() for t in tokenize(text)]
    if drop_stop:
        ts = [t for t in ts if t not in STOP]
    return ts


def split_sections(md: str):
    """按 Markdown 标题切分章节, 返回 [{level,title,content,line}]。"""
    lines = md.splitlines()
    secs, cur = [], {"level": 0, "title": "ROOT", "content": [], "line": 1}
    for i, ln in enumerate(lines, 1):
        m = re.match(r"^(#{1,4})\s+(.*)$", ln)
        if m:
            if cur["content"]:
                secs.append({**cur, "content": "\n".join(cur["content"]).strip()})
            cur = {"level": len(m.group(1)), "title": m.group(2).strip(), "content": [], "line": i}
        else:
            cur["content"].append(ln)
    if cur["content"]:
        secs.append({**cur, "content": "\n".join(cur["content"]).strip()})
    return secs


CASE_HEAD = re.compile(r"^###\s*案例\s*(\d{1,3})\s*[｜|]\s*(.+)$")


def parse_cases(md: str):
    """解析五段式故障案例库。"""
    lines = md.splitlines()
    cases, cur = [], None
    for ln in lines:
        m = CASE_HEAD.match(ln.strip())
        if m:
            if cur:
                cases.append(cur)
            cur = {"case_no": int(m.group(1)), "title": m.group(2).strip(),
                   "phenomenon": "", "steps": "", "root_cause": "", "solution": "", "prevention": "", "raw": []}
            continue
        if cur is None:
            continue
        cur["raw"].append(ln)
        s = ln.strip()
        for key, label in [("phenomenon", "现象"), ("steps", "排查步骤"), ("root_cause", "根本原因"),
                           ("solution", "处理方案"), ("prevention", "预防措施")]:
            if s.startswith(f"- **{label}**") or s.startswith(f"- **{label}**："):
                cur[key] = re.sub(r"^-\s*\*\*[^*]+\*\*[：:]?", "", s).strip()
    if cur:
        cases.append(cur)
    for c in cases:
        c["raw"] = "\n".join(c["raw"]).strip()
    return cases


def table_blocks(md: str):
    """提取 Markdown 表格块（连续以 | 开头的行）。"""
    blocks, buf = [], []
    for ln in md.splitlines():
        if ln.strip().startswith("|"):
            buf.append(ln)
        else:
            if buf:
                blocks.append("\n".join(buf)); buf = []
    if buf:
        blocks.append("\n".join(buf))
    return blocks


def source_hash(text: str) -> str:
    import hashlib
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
