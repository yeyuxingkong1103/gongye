# -*- coding: utf-8 -*-
"""简易 Markdown → docx 转换器（面向本工单的 PRD，支持：标题/段落/表格/代码块/列表/引用）。

说明：Mermaid 代码块在 PDF 中保留为“源码 + 图注”，以便评审在支持 Mermaid 的环境中复现渲染
（Word/PDF 无法直接渲染 Mermaid，若强行截图会丢失可复现性）。

用法：python md2docx.py <in.md> <out.docx>
"""
import os
import re
import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Cm


def set_font(run, size=10.5, bold=False, color=None, mono=False):
    name = "Consolas" if mono else "微软雅黑"
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")


def add_par(doc, text, size=10.5, bold=False, color=None, align=None, indent=0, mono=False):
    p = doc.add_paragraph()
    r = p.add_run(text)
    set_font(r, size=size, bold=bold, color=color, mono=mono)
    p.alignment = align if align is not None else WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.2
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    return p


def add_code(doc, lines):
    for ln in lines:
        p = doc.add_paragraph()
        r = p.add_run(ln if ln else " ")
        set_font(r, size=8, mono=True, color=(0x33, 0x33, 0x33))
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        p.paragraph_format.left_indent = Cm(0.4)
        shd = p._p.get_or_add_pPr()
        el = shd.makeelement(qn("w:shd"), {qn("w:fill"): "F2F2F2"})
        shd.append(el)


def add_table(doc, rows):
    if not rows:
        return
    ncol = max(len(r) for r in rows)
    t = doc.add_table(rows=0, cols=ncol)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        cells = t.add_row().cells
        for j in range(ncol):
            val = row[j] if j < len(row) else ""
            cells[j].text = ""
            p = cells[j].paragraphs[0]
            r = p.add_run(val)
            set_font(r, size=8.5, bold=(i == 0),
                     color=(0xFF, 0xFF, 0xFF) if i == 0 else None)
            if i == 0:
                tcPr = cells[j]._tc.get_or_add_tcPr()
                el = tcPr.makeelement(qn("w:shd"), {qn("w:fill"): "2E75B6"})
                tcPr.append(el)


def split_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def clean(text):
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    text = re.sub(r"\[(.+?)\]\((.+?)\)", r"\1", text)
    return text


def convert(md_path, docx_path):
    with open(md_path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(29.7)
    sec.page_height = Cm(21.0)
    sec.orientation = 1
    sec.left_margin = Cm(1.5)
    sec.right_margin = Cm(1.5)
    sec.top_margin = Cm(1.5)
    sec.bottom_margin = Cm(1.5)

    i = 0
    in_code = False
    code_buf = []
    mermaid_count = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            if not in_code:
                in_code = True
                code_buf = []
                lang = line[3:].strip()
                if lang == "mermaid":
                    mermaid_count += 1
                    add_par(doc, "【图 %d】Mermaid 图源码（可在支持 Mermaid 的编辑器直接渲染，图为 PRD 正式版）"
                            % mermaid_count, size=9, bold=True, color=(0x1F, 0x4E, 0x79))
                elif lang:
                    add_par(doc, "【代码块】%s" % lang, size=9, bold=True, color=(0x1F, 0x4E, 0x79))
            else:
                in_code = False
                add_code(doc, code_buf)
                doc.add_paragraph()
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        s = line.strip()
        if not s:
            i += 1
            continue
        if s.startswith("#"):
            level = len(s) - len(s.lstrip("#"))
            text = clean(s[level:].strip())
            sizes = {1: 17, 2: 14, 3: 12, 4: 11}
            colors = {1: (0x1F, 0x4E, 0x79), 2: (0x2E, 0x75, 0xB6), 3: (0x40, 0x40, 0x40),
                      4: (0x40, 0x40, 0x40)}
            add_par(doc, text, size=sizes.get(level, 11), bold=True,
                    color=colors.get(level, (0x40, 0x40, 0x40)))
        elif s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                r = split_row(lines[i])
                if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r):
                    rows.append([clean(c) for c in r])
                i += 1
            add_table(doc, rows)
            doc.add_paragraph()
            continue
        elif s.startswith("> "):
            add_par(doc, clean(s[2:]), size=9.5, color=(0x59, 0x59, 0x59), indent=0.6)
        elif re.match(r"^[-*] ", s):
            add_par(doc, "· " + clean(s[2:]), size=10, indent=0.4)
        elif re.match(r"^\d+\. ", s):
            add_par(doc, clean(s), size=10, indent=0.4)
        elif s.startswith("---"):
            add_par(doc, "—" * 60, size=8, color=(0xBF, 0xBF, 0xBF))
        else:
            add_par(doc, clean(s), size=10.5)
        i += 1

    doc.save(docx_path)
    return mermaid_count


if __name__ == "__main__":
    n = convert(sys.argv[1], sys.argv[2])
    print("converted, mermaid blocks:", n)
