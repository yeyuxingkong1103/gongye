# -*- coding: utf-8 -*-
"""解析器基类与公共工具。"""
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List

from ..models import AssetRecord, ParsedBlock, ParsedDocument


class BaseParser(ABC):
    """所有解析器的统一接口。

    子类只需要实现 `parse_blocks`，把不同格式统一转成 ParsedBlock 列表；
    文档壳（doc_id/asset_id/title/meta）由基类负责。
    """

    name = "base"

    @abstractmethod
    def parse_blocks(self, path: Path, asset: AssetRecord) -> List[ParsedBlock]:
        """把文件解析为结构化块。"""

    def parse(self, path: Path, asset: AssetRecord) -> ParsedDocument:
        """解析入口：补齐文档级元信息。"""
        blocks = self.parse_blocks(path, asset)
        doc = ParsedDocument(
            doc_id=asset.asset_id.replace("KB-", "DOC-"),
            asset_id=asset.asset_id,
            title=Path(asset.rel_path).stem,
            doc_type=path.suffix.lower().lstrip("."),
            blocks=blocks,
            meta={
                "rel_path": asset.rel_path,
                "biz_category": asset.biz_category,
                "source_hash": asset.source_hash,
                "repo_commit": asset.repo_commit,
                "parser": self.name,
                "page_count": asset.page_count,
            },
        )
        return doc


def make_block(index: int, block_type: str, text: str, section: str = "",
               page: int = 0, table=None, bbox=None, meta=None, image_path: str = "") -> ParsedBlock:
    """构造解析块，block_id 在一份文档内按顺序编号。"""
    return ParsedBlock(
        block_id=f"B{index:04d}",
        block_type=block_type,
        text=text.strip(),
        page=page,
        section=section,
        table=table,
        bbox=bbox,
        image_path=image_path,
        meta=meta or {},
    )


def parse_markdown_table(lines: List[str]) -> List[List[str]]:
    """把 Markdown 表格行转换为二维数组，自动跳过 `---` 分隔行。"""
    rows: List[List[str]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells):
            continue  # 表头分隔线
        rows.append(cells)
    return rows


def table_to_text(table: List[List[str]]) -> str:
    """把二维表格转成“表头: 值”的可检索文本，避免列语义丢失。"""
    if not table:
        return ""
    header = table[0]
    lines = []
    for row in table[1:]:
        pairs = []
        for idx, cell in enumerate(row):
            key = header[idx] if idx < len(header) else f"列{idx + 1}"
            if cell:
                pairs.append(f"{key}={cell}")
        if pairs:
            lines.append("；".join(pairs))
    return "\n".join(lines) if lines else " | ".join(header)
