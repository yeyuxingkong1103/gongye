# -*- coding: utf-8 -*-
"""Markdown 跨页表格解析工具（供文档解析与图谱抽取复用）。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

PAGE_RE = re.compile(r"<!--\s*page:\s*(\d+)\s*-->")
TABLE_SEP_RE = re.compile(r"^\s*\|?[\s:\-|]+\|?\s*$")


@dataclass
class Table:
    """跨页合并后的表格。"""

    header: List[str]
    rows: List[List[str]]
    page_start: int
    page_end: int
    section: str = ""
    table_id: str = ""

    def to_dict(self) -> Dict:
        return {
            "table_id": self.table_id, "header": self.header, "rows": self.rows,
            "page_start": self.page_start, "page_end": self.page_end,
            "section": self.section, "row_count": len(self.rows),
            "header_complete": bool(self.header),
        }


def page_at(text: str, pos: int) -> int:
    """返回指定字符位置所在页码（由 <!-- page: N --> 标记推断）。"""
    page = 1
    for mark in PAGE_RE.finditer(text):
        if mark.start() <= pos:
            page = int(mark.group(1))
    return page


def split_pages(text: str) -> List[Tuple[int, str]]:
    parts = PAGE_RE.split(text)
    if len(parts) == 1:
        return [(1, text)]
    pages: List[Tuple[int, str]] = []
    if parts[0].strip():
        pages.append((1, parts[0]))
    for i in range(1, len(parts), 2):
        pages.append((int(parts[i]), parts[i + 1]))
    return pages or [(1, text)]


def extract_tables(content: str) -> List[Tuple[List[str], List[List[str]]]]:
    """提取 Markdown 表格，返回 (表头, 数据行)。"""
    blocks, current = [], []
    for line in content.splitlines():
        if line.strip().startswith("|") and line.count("|") >= 2:
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    tables = []
    for block in blocks:
        clean = [line for line in block if not TABLE_SEP_RE.match(line)]
        if len(clean) < 2:
            continue
        header = [cell.strip() for cell in clean[0].strip().strip("|").split("|")]
        rows = [[cell.strip() for cell in row.strip().strip("|").split("|")]
                for row in clean[1:]]
        tables.append((header, rows))
    return tables


def merge_tables(text: str) -> List[Table]:
    """合并跨页续表：表头一致则续接数据行，并记录起止页码。"""
    tables: List[Table] = []
    pending: Table | None = None
    for page_no, content in split_pages(text):
        for header, rows in extract_tables(content):
            if pending and header == pending.header:
                pending.rows.extend(rows)
                pending.page_end = page_no
                continue
            if pending:
                tables.append(pending)
            pending = Table(header=header, rows=rows, page_start=page_no, page_end=page_no)
    if pending:
        tables.append(pending)
    for table in tables:  # 续表重复出现的表头行需要剔除
        table.rows = [row for row in table.rows if row != table.header]
    return tables
