# -*- coding: utf-8 -*-
"""解析器工厂：按扩展名选择解析器，未知格式抛出明确异常。"""
from pathlib import Path

from .base import BaseParser
from .docx_parser import DocxParser
from .image_parser import ImageParser
from .markdown_parser import MarkdownParser
from .pdf_parser import PDFParser
from .xlsx_parser import XlsxParser


class ParserFactory:
    """扩展名 → 解析器实例的映射。"""

    def __init__(self) -> None:
        self._parsers = {
            ".md": MarkdownParser(),
            ".pdf": PDFParser(),
            ".docx": DocxParser(),
            ".xlsx": XlsxParser(),
            ".png": ImageParser(),
            ".jpg": ImageParser(),
            ".jpeg": ImageParser(),
        }

    def get(self, path: Path) -> BaseParser:
        """返回该文件对应的解析器。"""
        parser = self._parsers.get(Path(path).suffix.lower())
        if parser is None:
            raise ValueError(f"不支持的格式：{path.suffix}")
        return parser
