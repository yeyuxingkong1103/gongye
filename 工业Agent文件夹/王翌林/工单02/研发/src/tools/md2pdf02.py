# -*- coding: utf-8 -*-
"""Markdown → 可打印 HTML（图片内联 base64），供 Edge 无头打印为 PDF。"""
import argparse
import base64
import mimetypes
import re
from pathlib import Path

import markdown

CSS = """
@page { size: A4; margin: 16mm 14mm; }
* { box-sizing: border-box; }
body { font-family: "Microsoft YaHei","Noto Sans CJK SC","Segoe UI",sans-serif;
       font-size: 10.5pt; line-height: 1.65; color: #1f2328; }
h1 { font-size: 20pt; text-align: center; margin: 0 0 10pt; color:#0d3b66; }
h2 { font-size: 14pt; margin: 16pt 0 6pt; padding-left: 8pt; border-left: 4pt solid #1f4e79; color:#0d3b66; }
h3 { font-size: 12pt; margin: 12pt 0 5pt; color:#1f4e79; }
p { margin: 4pt 0; text-align: justify; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 9pt; page-break-inside: auto; }
th { background: #1f4e79; color: #fff; padding: 5pt; border: 0.5pt solid #b8c4d0; text-align: left; }
td { padding: 4pt 5pt; border: 0.5pt solid #c9d3dd; vertical-align: top; }
tr:nth-child(even) td { background: #f5f8fb; }
code { background:#eef2f6; padding:0 3pt; border-radius:2pt; font-size:9pt; }
pre { background:#0f172a; color:#e2e8f0; padding:8pt; border-radius:5pt; font-size:8.5pt;
      white-space:pre-wrap; word-break:break-all; }
pre code { background:transparent; color:inherit; }
blockquote { margin: 6pt 0; padding: 5pt 10pt; border-left: 3pt solid #94a3b8; background:#f1f5f9; color:#334155; font-size:9.5pt; }
img { display:block; width:auto; max-width:100%; max-height: 120mm; margin: 6pt auto; page-break-inside: avoid; }
ul, ol { margin: 4pt 0 8pt 18pt; }
li { margin: 2pt 0; }
hr { border:0; border-top:0.5pt solid #cbd5e1; margin:10pt 0; }
"""

IMG_RE = re.compile(r'<img([^>]*?)src="([^"]+)"([^>]*?)>')


def inline_images(html_text: str, base: Path) -> str:
    def repl(m):
        src = m.group(2)
        if src.startswith(("http://", "https://", "data:")):
            return m.group(0)
        p = (base / src).resolve()
        if not p.exists():
            return m.group(0)
        mime = mimetypes.guess_type(str(p))[0] or "image/png"
        b64 = base64.b64encode(p.read_bytes()).decode()
        return f'<img{m.group(1)}src="data:{mime};base64,{b64}"{m.group(3)}>'
    return IMG_RE.sub(repl, html_text)


def convert(md_path: Path, out_html: Path, title: str) -> Path:
    md_text = md_path.read_text(encoding="utf-8")
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])
    body = inline_images(body, md_path.parent)
    html_text = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{title}</title><style>{CSS}</style></head><body>{body}</body></html>"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html_text, encoding="utf-8")
    return out_html


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()
    p = convert(Path(args.md), Path(args.out), args.title)
    print("HTML", p, p.stat().st_size)


if __name__ == "__main__":
    main()
