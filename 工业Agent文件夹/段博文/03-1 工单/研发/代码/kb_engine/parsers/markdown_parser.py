# -*- coding: utf-8 -*-
"""Markdown 解析器：保留标题层级、段落、列表与表格结构。

工业知识库的原始资料以 Markdown 为主，因此本解析器是“保真度基线”：
后续 PDF/DOCX/XLSX 解析器都对齐它输出的 block 结构。
"""
import re
from pathlib import Path
from typing import List

from ..models import AssetRecord, ParsedBlock
from ..utils import normalize_text
from .base import BaseParser, make_block, parse_markdown_table, table_to_text


class MarkdownParser(BaseParser):
    """按行扫描的轻量 Markdown 解析器，不依赖第三方库。"""

    name = "markdown"

    def parse_blocks(self, path: Path, asset: AssetRecord) -> List[ParsedBlock]:
        """逐行识别标题、表格、段落与列表。"""
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        blocks: List[ParsedBlock] = []
        section_stack: List[tuple] = []      # [(level, title)]
        buffer: List[str] = []              # 段落缓冲区
        idx = 0

        def current_section() -> str:
            return " / ".join(t for _, t in section_stack)

        def flush_paragraph() -> None:
            nonlocal idx
            if not buffer:
                return
            text = normalize_text("\n".join(buffer))
            if text:
                blocks.append(make_block(len(blocks) + 1, "paragraph", text, current_section()))
            buffer.clear()

        while idx < len(lines):
            line = lines[idx]
            if line.strip().startswith("|"):
                flush_paragraph()
                table_lines = []
                while idx < len(lines) and lines[idx].strip().startswith("|"):
                    table_lines.append(lines[idx])
                    idx += 1
                table = parse_markdown_table(table_lines)
                blocks.append(make_block(
                    len(blocks) + 1, "table", table_to_text(table), current_section(),
                    table=table, meta={"rows": len(table), "cols": len(table[0]) if table else 0},
                ))
                continue

            heading = re.match(r"^(#{1,6})\s+(.*)$", line)
            if heading:
                flush_paragraph()
                level, title = len(heading.group(1)), normalize_text(heading.group(2))
                while section_stack and section_stack[-1][0] >= level:
                    section_stack.pop()
                section_stack.append((level, title))
                blocks.append(make_block(len(blocks) + 1, "heading", title, current_section(),
                                         meta={"level": level}))
                idx += 1
                continue

            if not line.strip():
                flush_paragraph()
            else:
                buffer.append(line.strip())
            idx += 1

        flush_paragraph()
        return blocks
