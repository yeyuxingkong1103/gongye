# -*- coding: utf-8 -*-
"""多格式解析：Markdown/CSV/文本直读，PDF/DOCX 走可选依赖，扫描件留 OCR 接口。"""
from pathlib import Path
from rag.textutil import split_sections, table_blocks, parse_cases

SUPPORTED = {".md": "markdown", ".markdown": "markdown", ".txt": "text",
             ".csv": "table", ".pdf": "pdf", ".docx": "docx", ".xlsx": "excel"}


def parse_markdown(path):
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    return {"doc_name": Path(path).name, "text": text, "format": "markdown",
            "sections": [s for s in split_sections(text) if s["level"] > 0],
            "tables": table_blocks(text), "cases": parse_cases(text), "ocr": False}


def parse_text(path):
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    return {"doc_name": Path(path).name, "text": text, "format": "text",
            "sections": [], "tables": [], "cases": [], "ocr": False}


def parse_table(path):
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    rows = [ln for ln in text.splitlines() if ln.strip()]
    return {"doc_name": Path(path).name, "text": text, "format": "table",
            "sections": [], "tables": ["\n".join(rows)], "cases": [], "rows": max(0, len(rows) - 1)}


def parse_pdf(path):
    try:
        from pypdf import PdfReader
        text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
        return {"doc_name": Path(path).name, "text": text, "format": "pdf",
                "sections": [], "tables": [], "cases": [], "ocr": False}
    except Exception as e:
        return {"doc_name": Path(path).name, "text": "", "format": "pdf", "error": f"pdf_reader:{e}",
                "sections": [], "tables": [], "cases": [], "ocr": True}


def parse_docx(path):
    try:
        import docx
        d = docx.Document(str(path))
        text = "\n".join(p.text for p in d.paragraphs)
        return {"doc_name": Path(path).name, "text": text, "format": "docx", "sections": [],
                "tables": [], "cases": [], "ocr": False}
    except Exception as e:
        return {"doc_name": Path(path).name, "text": "", "format": "docx", "error": f"docx:{e}",
                "sections": [], "tables": [], "cases": [], "ocr": True}


def parse_scan(path):
    """扫描件：预留 OCR 接口，未接入时返回占位并标记 ocr=True。"""
    return {"doc_name": Path(path).name, "text": "", "format": "scan", "ocr": True,
            "error": "ocr_not_configured", "sections": [], "tables": [], "cases": []}


def parse_document(path):
    path = Path(path)
    fmt = SUPPORTED.get(path.suffix.lower())
    if fmt == "markdown":
        return parse_markdown(path)
    if fmt == "text":
        return parse_text(path)
    if fmt == "table":
        return parse_table(path)
    if fmt == "pdf":
        return parse_pdf(path)
    if fmt == "docx":
        return parse_docx(path)
    return parse_scan(path)
