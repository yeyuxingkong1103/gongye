# -*- coding: utf-8 -*-
"""任务1/2：工业文档结构化解析（Markdown/PDF/Word/Excel/SVG）。

核心能力
--------
* 保留章节树、页码、标题、表格编号等元信息，不只提取纯文本；
* ``<!-- page: N -->`` 模拟 PDF 分页，跨页续表自动合并同一表头并记录起止页；
* LOTO / 安全警告框与所属章节绑定，输出 ``safety_blocks``，避免被切走；
* SVG 电气图纸渲染为 PNG，并按元器件坐标裁切为图片切片；
* 解析结果与图片切片写入 ``data/parsed`` 与 MongoDB（DocStore）。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.utils import json_write, safe_name
from .md_tables import Table, merge_tables, page_at

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
SAFETY_RE = re.compile(r"(LOTO|安全警告|挂牌上锁|必须停电|验电|放电)")


@dataclass
class Section:
    """章节节点。"""

    heading: str
    level: int
    page: int
    text: str = ""
    tables: List[Table] = field(default_factory=list)
    safety_blocks: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "heading": self.heading, "level": self.level, "page": self.page,
            "text": self.text, "tables": [t.to_dict() for t in self.tables],
            "safety_blocks": self.safety_blocks,
        }


class DocumentParser:
    """多格式文档解析器（离线等价实现，接口对齐 MinerU 产物结构）。"""

    def __init__(self, image_dir: Path = CONFIG.IMAGE_DIR) -> None:
        self.image_dir = Path(image_dir)
        self.image_dir.mkdir(parents=True, exist_ok=True)

    # ---------------- 统一入口 ----------------
    def parse(self, path: Path, doc_id: str, rel_path: str) -> Dict:
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix in {".md", ".txt"}:
            result = self._parse_markdown(path, doc_id, rel_path)
        elif suffix == ".pdf":
            result = self._parse_pdf(path, doc_id, rel_path)
        elif suffix == ".docx":
            result = self._parse_docx(path, doc_id, rel_path)
        elif suffix == ".xlsx":
            result = self._parse_xlsx(path, doc_id, rel_path)
        elif suffix == ".svg":
            result = self._parse_svg(path, doc_id, rel_path)
        else:
            result = {"doc_id": doc_id, "path": rel_path, "fmt": suffix,
                      "sections": [], "tables": [], "images": [], "raw_text": "",
                      "char_count": 0, "page_count": 1}
        result.update({"doc_id": doc_id, "path": rel_path, "fmt": suffix})
        return result

    def save(self, result: Dict) -> Path:
        out = CONFIG.PARSED_DIR / f"{result['doc_id']}.json"
        json_write(out, result)
        return out

    # ---------------- Markdown ----------------
    def _parse_markdown(self, path: Path, doc_id: str, rel_path: str) -> Dict:
        text = path.read_text(encoding="utf-8", errors="ignore")
        tables = merge_tables(text)
        sections: List[Section] = []
        current = Section(heading="（文档开头）", level=0, page=1)
        page = 1
        safety_quote_open = False
        for raw in text.splitlines():
            mark = re.match(r"<!--\s*page:\s*(\d+)\s*-->", raw.strip())
            if mark:
                page = int(mark.group(1))
                safety_quote_open = False
                continue
            heading = HEADING_RE.match(raw)
            if heading:
                if current.text.strip() or current.heading != "（文档开头）":
                    sections.append(current)
                current = Section(heading=heading.group(2).strip(),
                                  level=len(heading.group(1)), page=page)
                continue
            current.text += raw + "\n"
            is_quote = raw.strip().startswith(">")
            if SAFETY_RE.search(raw):
                current.safety_blocks.append(raw.strip())
                safety_quote_open = is_quote
            elif is_quote and safety_quote_open and current.safety_blocks:
                # 安全警告框常跨多行，续行并入同一 blockquote，避免残压等信息被截断
                current.safety_blocks[-1] += " " + raw.strip().lstrip("> ").strip()
            elif not is_quote:
                safety_quote_open = False
        if current.text.strip() or current.heading != "（文档开头）":
            sections.append(current)

        for idx, table in enumerate(tables):
            table.table_id = f"{doc_id}-T{idx + 1:02d}"
            owner = self._owner_section(table, sections)
            table.section = owner.heading
            owner.tables.append(table)

        images = []
        for idx, (alt, src) in enumerate(IMAGE_RE.findall(text)):
            images.append({"alt": alt, "source": src, "index": idx,
                           "page": page_at(text, text.find(src))})
        images += self._slice_svg(path, doc_id) if path.suffix.lower() == ".svg" else []
        return {
            "doc_id": doc_id, "path": rel_path, "fmt": path.suffix.lower(),
            "char_count": len(text), "page_count": max([s.page for s in sections] + [1]),
            "sections": [s.to_dict() for s in sections],
            "tables": [t.to_dict() for t in tables], "images": images,
            "safety_blocks": [b for s in sections for b in s.safety_blocks],
            "raw_text": text,
        }

    @staticmethod
    def _owner_section(table: Table, sections: List[Section]) -> Section:
        """按页码把表格挂到覆盖它的章节（找不到则挂最后一个章节）。"""
        for sec in sections:
            if sec.page <= table.page_start:
                return sec
        return sections[-1] if sections else Section("（文档开头）", 0, 1)

    # ---------------- 其他格式 ----------------
    def _parse_pdf(self, path: Path, doc_id: str, rel_path: str) -> Dict:
        import fitz  # PyMuPDF

        doc = fitz.open(path)
        sections, raw = [], []
        for page_no, page in enumerate(doc, start=1):
            text = page.get_text("text")
            raw.append(text)
            sections.append(Section(heading=f"第{page_no}页", level=1,
                                    page=page_no, text=text).to_dict())
        return {"doc_id": doc_id, "path": rel_path, "fmt": ".pdf",
                "char_count": sum(len(t) for t in raw), "page_count": len(sections),
                "sections": sections, "tables": [], "images": [],
                "safety_blocks": [line for t in raw for line in t.splitlines() if SAFETY_RE.search(line)],
                "raw_text": "\n".join(raw)}

    def _parse_docx(self, path: Path, doc_id: str, rel_path: str) -> Dict:
        from docx import Document

        doc = Document(str(path))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        tables = []
        for idx, table in enumerate(doc.tables):
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            tables.append(Table(header=rows[0] if rows else [], rows=rows[1:],
                                page_start=1, page_end=1, table_id=f"{doc_id}-T{idx + 1:02d}"))
        text = "\n".join(paragraphs)
        return {"doc_id": doc_id, "path": rel_path, "fmt": ".docx",
                "char_count": len(text), "page_count": 1,
                "sections": [Section("正文", 1, 1, text).to_dict()],
                "tables": [t.to_dict() for t in tables], "images": [],
                "safety_blocks": [p for p in paragraphs if SAFETY_RE.search(p)],
                "raw_text": text}

    def _parse_xlsx(self, path: Path, doc_id: str, rel_path: str) -> Dict:
        import openpyxl

        wb = openpyxl.load_workbook(path, data_only=True)
        sections, tables = [], []
        for sheet in wb.worksheets:
            rows = [[("" if c is None else str(c)) for c in row]
                    for row in sheet.iter_rows(values_only=True)]
            rows = [r for r in rows if any(r)]
            if not rows:
                continue
            tables.append(Table(header=rows[0], rows=rows[1:], page_start=1, page_end=1,
                                table_id=f"{doc_id}-{safe_name(sheet.title)}").to_dict())
            sections.append(Section(sheet.title, 1, 1, "\n".join("|".join(r) for r in rows)).to_dict())
        return {"doc_id": doc_id, "path": rel_path, "fmt": ".xlsx", "char_count": 0,
                "page_count": len(sections), "sections": sections, "tables": tables,
                "images": [], "safety_blocks": [], "raw_text": ""}

    def _parse_svg(self, path: Path, doc_id: str, rel_path: str) -> Dict:
        tree = ET.parse(path)
        texts = [elem.text.strip() for elem in tree.getroot().iter()
                 if elem.tag.endswith("text") and elem.text and elem.text.strip()]
        raw = "\n".join(texts)
        return {"doc_id": doc_id, "path": rel_path, "fmt": ".svg",
                "char_count": len(raw), "page_count": 1,
                "sections": [Section("电气原理图", 1, 1, raw).to_dict()],
                "tables": [], "images": self._slice_svg(path, doc_id),
                "safety_blocks": [t for t in texts if SAFETY_RE.search(t)],
                "raw_text": raw}

    def _slice_svg(self, svg_path: Path, doc_id: str) -> List[Dict]:
        """SVG 渲染 + 按元器件坐标裁切图片切片，返回切片元信息。"""
        try:
            import fitz

            out_dir = self.image_dir / safe_name(doc_id)
            out_dir.mkdir(parents=True, exist_ok=True)
            doc = fitz.open(svg_path)
            page = doc[0]
            scale = 2.0
            full = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
            full_path = out_dir / "drawing_full.png"
            full.save(str(full_path))
            tree = ET.parse(svg_path)
            slices = [{"alt": "整图", "slice": str(full_path.relative_to(CONFIG.DATA_DIR)),
                       "index": -1, "page": 1}]
            for idx, elem in enumerate(tree.getroot().iter()):
                if "component" not in (elem.attrib.get("class") or ""):
                    continue
                tag = elem.attrib.get("data-tag", "")
                match = re.search(r"translate\(([\d.]+),([\d.]+)\)", elem.attrib.get("transform", ""))
                if not tag or not match:
                    continue
                x, y = float(match.group(1)), float(match.group(2))
                rect = fitz.Rect(x - 4, y - 4, x + 124, y + 64)
                pix = page.get_pixmap(clip=rect, matrix=fitz.Matrix(scale, scale))
                name = f"{idx:02d}_{safe_name(tag)}.png"
                pix.save(str(out_dir / name))
                slices.append({"alt": tag, "slice": str((out_dir / name).relative_to(CONFIG.DATA_DIR)),
                               "index": idx, "page": 1})
            return slices
        except Exception:
            return []
