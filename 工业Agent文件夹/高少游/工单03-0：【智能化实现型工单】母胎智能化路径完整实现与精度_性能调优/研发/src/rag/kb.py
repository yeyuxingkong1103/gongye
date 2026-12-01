# -*- coding: utf-8 -*-
"""知识库加载：8 大目录 Markdown 资产，带分类与来源哈希。"""
import os, hashlib
from pathlib import Path

CATEGORY_MAP = {
    "制度文件": "制度文件", "故障库": "故障库", "点检标准": "点检标准", "备件管理": "备件管理",
    "台账与票样": "台账与票样", "应急演练": "应急演练", "保养计划": "保养计划", "培训材料": "培训材料",
}


def iter_docs(root):
    root = Path(root)
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root)
        cat = CATEGORY_MAP.get(rel.parts[0], "其他") if len(rel.parts) > 1 else "根目录"
        text = p.read_text(encoding="utf-8", errors="ignore")
        yield {
            "doc_id": hashlib.md5(str(rel).replace("\\", "/").encode()).hexdigest()[:10],
            "doc_name": p.name,
            "rel_path": str(rel).replace("\\", "/"),
            "category": cat,
            "size": len(text.encode("utf-8")),
            "chars": len(text),
            "source_hash": hashlib.sha1(text.encode("utf-8")).hexdigest()[:16],
            "text": text,
        }


def load_docs(root):
    """加载知识库文档；排除 README 与 resume（个人总结类，不进入生产知识库）。"""
    return [d for d in iter_docs(root)
            if d["doc_name"].lower() != "readme.md" and not d["rel_path"].startswith("resume/")]


def doc_by_name(docs, name):
    for d in docs:
        if d["doc_name"] == name:
            return d
    return None
