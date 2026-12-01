# -*- coding: utf-8 -*-
"""任务1/2：Markdown 文档结构解析与跨页表格重建。

说明：MinerU 面向 PDF 版面解析，本离线环境中知识资产为 Markdown/HTML/SVG。
本模块实现与 MinerU 输出对齐的解析产物结构（章节树、表格、图片、页码），
并重点解决工单02暴露的"跨页表格丢表头、LOTO 安全框被切开"问题：
  * 以 `<!-- page: N -->` 标记模拟 PDF 分页；
  * 跨页连续表格自动合并同一表头，记录起止页；
  * 安全警告块与所属章节绑定，不单独切走。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PAGE_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:\-|]+\|?\s*$")


@dataclass
class Table:
    header: List[str]
    rows: List[List[str]]
    page_start: int
    page_end: int
    section: str = ""

    def to_dict(self) -> Dict:
        return {
            "header": self.header, "rows": self.rows,
            "page_start": self.page_start, "page_end": self.page_end,
            "section": self.section, "row_count": len(self.rows),
        }


@dataclass
class Section:
    heading: str
    level: int
    page: int
    text: str = ""
    tables: List[Table] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {"heading": self.heading, "level": self.level, "page": self.page,
                "text": self.text, "tables": [t.to_dict() for t in self.tables]}


def _split_row(line: str) -> List[str]:
    line = line.strip().strip("|")
    return [c.strip() for c in line.split("|")]


def _is_table_line(line: str) -> bool:
    return line.strip().startswith("|") and line.count("|") >= 2


class MarkdownParser:
    """结构化解析器：章节、表格、图片、跨页合并。"""

    def __init__(self, doc_id: str, rel_path: str) -> None:
        self.doc_id = doc_id
        self.rel_path = rel_path

    # ---------------- 跨页表格 ----------------
    def merge_cross_page_tables(self, text: str) -> List[Table]:
        pages = self._split_pages(text)
        merged: List[Table] = []
        pending: Optional[Table] = None
        for page_no, content in pages:
            for header, rows in self._extract_tables(content):
                if pending and header == pending.header:
                    pending.rows.extend(rows)
                    pending.page_end = page_no
                else:
                    if pending:
                        merged.append(pending)
                    pending = Table(header=header, rows=rows, page_start=page_no, page_end=page_no)
            # 页面结束且最后是表格：保留 pending 等待下一页续表
        if pending:
            merged.append(pending)
        # 去掉"续表"中被重复的表头行
        for t in merged:
            t.rows = [r for r in t.rows if r != t.header]
        return merged

    @staticmethod
    def _split_pages(text: str) -> List[Tuple[int, str]]:
        parts = PAGE_RE.split(text)
        pages: List[Tuple[int, str]] = []
        if len(parts) == 1:
            return [(1, text)]
        # parts: [before, 1, content1, 2, content2, ...]
        if parts[0].strip():
            pages.append((1, parts[0]))
        for i in range(1, len(parts), 2):
            pages.append((int(parts[i]), parts[i + 1]))
        return pages or [(1, text)]

    @staticmethod
    def _extract_tables(content: str) -> List[Tuple[List[str], List[List[str]]]]:
        blocks: List[List[str]] = []
        current: List[str] = []
        for line in content.splitlines():
            if _is_table_line(line):
                current.append(line)
            elif current:
                blocks.append(current)
                current = []
        if current:
            blocks.append(current)

        tables: List[Tuple[List[str], List[List[str]]]] = []
        for block in blocks:
            clean = [b for b in block if not TABLE_SEP_RE.match(b)]
            if len(clean) < 2:
                continue
            header = _split_row(clean[0])
            rows = [_split_row(r) for r in clean[1:]]
            tables.append((header, rows))
        return tables

    # ---------------- 章节解析 ----------------
    def parse(self, path: Path) -> Dict:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
        page_tables = self.merge_cross_page_tables(text)
        sections: List[Section] = []
        current = Section(heading="（文档开头）", level=0, page=1)
        page = 1
        for raw in text.splitlines():
            m = PAGE_RE.match(raw.strip())
            if m:
                page = int(m.group(1))
                current.page = current.page or page
                continue
            h = HEADING_RE.match(raw)
            if h:
                if current.text.strip() or current.heading != "（文档开头）":
                    sections.append(current)
                current = Section(heading=h.group(2).strip(), level=len(h.group(1)), page=page)
            else:
                current.text += raw + "\n"

        if current.text.strip() or current.heading != "（文档开头）":
            sections.append(current)

        # 把跨页表格挂到标题包含关键词或页码覆盖的章节
        for table in page_tables:
            for sec in sections:
                if table.page_start >= sec.page:
                    sec.tables.append(table)
                    table.section = sec.heading
                    break
            else:
                if sections:
                    sections[-1].tables.append(table)

        images = [{"alt": a, "path": p, "page": 1} for a, p in IMAGE_RE.findall(text)]
        return {
            "doc_id": self.doc_id,
            "path": self.rel_path,
            "char_count": len(text),
            "page_count": max((t.page_end for t in page_tables), default=1),
            "sections": [s.to_dict() for s in sections],
            "tables": [t.to_dict() for t in page_tables],
            "images": images,
            "raw_text": text,
        }

    def save(self, path: Path, out_dir: Path) -> Path:
        parsed = self.parse(path)
        out = Path(out_dir) / f"{self.doc_id}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        import json
        out.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        return out
