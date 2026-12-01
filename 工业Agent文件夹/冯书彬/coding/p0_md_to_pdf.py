"""P0 交付工具：Markdown -> 自包含 HTML -> Edge 无头打印 PDF。

用途：补齐工单01/02 的 .pdf 报告（核查报告 B1 缺口）；仅标准库 + 本机 Edge，class 封装。
诚实声明：PDF 为真实渲染导出，非占位；结果 JSON 记录真实字节数/页数，取不到写 null。
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "design"
DATA = ROOT / "test" / "data"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

# 导出任务三元组：(源 Markdown 文件名, 目标 PDF 文件名, 文档标题)
JOBS = (
    ("母胎产品业务解构与ROI核算报告.md", "母胎产品业务解构与ROI核算报告.pdf",
     "工单01｜母胎产品业务解构与 ROI 核算报告"),
    ("业务流程与Agent架构技术规格书.md", "业务流程与Agent架构技术规格书.pdf",
     "工单01｜系统业务流程图与 Agent 架构技术规格书（PRD）"),
    ("WO-002-现场排雷与通用RAG缺陷剖析报告.md", "WO-002-REPORT.pdf",
     "工单02｜现场排雷与通用 RAG 缺陷剖析报告（WO-002-REPORT）"),
)


class InlineRenderer:
    """行内 Markdown 渲染：行内代码、粗体、链接；输入先做 HTML 转义。"""

    _CODE = re.compile(r"`([^`]+)`")
    _BOLD = re.compile(r"\*\*(.+?)\*\*")
    _LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

    @classmethod
    def render(cls, text: str) -> str:
        """把一行纯文本渲染为 HTML 片段。

        参数 text: 已去除块级行首标记的原文。
        返回: 含转义的 HTML 字符串。
        """
        out = html.escape(text, quote=False)
        slots: list[str] = []

        def hold(match: re.Match) -> str:
            """暂存行内代码片段，避免其内部 ** 被粗体规则误伤。"""
            slots.append("<code>" + match.group(1) + "</code>")
            return f"\x00{len(slots) - 1}\x00"

        out = cls._CODE.sub(hold, out)
        out = cls._BOLD.sub(r"<strong>\1</strong>", out)
        out = cls._LINK.sub(r'<a href="\2">\1</a>', out)
        for i, frag in enumerate(slots):
            out = out.replace(f"\x00{i}\x00", frag)
        return out


class BlockRenderer:
    """块级 Markdown 渲染：标题、表格、列表、代码块、引用、分隔线、段落。"""

    _H = re.compile(r"^(#{1,6})\s+(.*)$")
    _LI = re.compile(r"^(?:[-*]|\d+\.)\s+(.*)$")

    def __init__(self, inline: InlineRenderer) -> None:
        """参数 inline: 行内渲染器实例（依赖注入，便于替换与单测）。"""
        self.inline = inline

    def render(self, md: str) -> str:
        """把整份 Markdown 渲染为 HTML 片段。

        参数 md: Markdown 全文。
        返回: 由块级标签拼接的 HTML 字符串。
        """
        lines, parts = md.splitlines(), []
        i, n = 0, len(lines)
        while i < n:
            s = lines[i].strip()
            if not s:
                i += 1
                continue
            if s.startswith("```"):
                buf, i = [], i + 1
                while i < n and not lines[i].strip().startswith("```"):
                    buf.append(html.escape(lines[i], quote=False))
                    i += 1
                i += 1
                parts.append("<pre><code>" + "\n".join(buf) + "</code></pre>")
                continue
            if s.startswith("|") and i + 1 < n and self._is_sep(lines[i + 1]):
                block = [lines[i]]
                i += 1
                while i < n and lines[i].strip().startswith("|"):
                    block.append(lines[i])
                    i += 1
                parts.append(self._table(block))
                continue
            m = self._H.match(s)
            if m:
                lv = len(m.group(1))
                parts.append(f"<h{lv}>" + self.inline.render(m.group(2)) + f"</h{lv}>")
                i += 1
                continue
            if s.startswith(">"):
                parts.append("<blockquote>" + self.inline.render(s.lstrip("> ")) + "</blockquote>")
                i += 1
                continue
            if re.fullmatch(r"-{3,}|\*{3,}|_{3,}", s):
                parts.append("<hr>")
                i += 1
                continue
            if self._LI.match(s):
                items = []
                while i < n:
                    mm = self._LI.match(lines[i].strip())
                    if not mm:
                        break
                    items.append("<li>" + self.inline.render(mm.group(1)) + "</li>")
                    i += 1
                parts.append("<ul>" + "".join(items) + "</ul>")
                continue
            buf, i = [s], i + 1
            while i < n and lines[i].strip() and not self._starts_block(lines[i].strip()):
                buf.append(lines[i].strip())
                i += 1
            parts.append("<p>" + self.inline.render(" ".join(buf)) + "</p>")
        return "\n".join(parts)

    @staticmethod
    def _is_sep(line: str) -> bool:
        """判断表格分隔行（| --- | :---: | 形式）是否成立。"""
        s = line.strip()
        return s.startswith("|") and "-" in s and bool(re.fullmatch(r"[\s\-:|]+", s))

    @staticmethod
    def _starts_block(s: str) -> bool:
        """判断一行是否开启新块，用于终止普通段落的合并。"""
        return (s.startswith(("#", ">", "```", "|", "- ", "* "))
                or bool(re.match(r"^\d+\.\s", s))
                or bool(re.fullmatch(r"-{3,}|\*{3,}|_{3,}", s)))

    def _table(self, block: list[str]) -> str:
        """把 Markdown 表格行渲染为 HTML table。

        参数 block: 含表头、分隔行及若干数据行的原始行列表。
        返回: <table> HTML 字符串。
        """
        def cells(row: str) -> list[str]:
            return [c.strip() for c in row.strip().strip("|").split("|")]

        head = cells(block[0])
        body = [cells(r) for r in block[2:]]
        th = "".join("<th>" + self.inline.render(c) + "</th>" for c in head)
        trs = "".join(
            "<tr>" + "".join("<td>" + self.inline.render(c) + "</td>" for c in row) + "</tr>"
            for row in body)
        return f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>"


class HtmlDocument:
    """把 HTML 片段包装为可打印的自包含 HTML（内联 CSS、中文字体、封面页脚）。"""

    # 打印样式（紧凑排版以控制单文件行数）；A4、中文字体、表格避免跨页断裂。
    CSS = """
    @page{size:A4;margin:16mm 14mm} *{box-sizing:border-box}
    body{font-family:"Microsoft YaHei","SimSun",sans-serif;color:#1a1a1a;font-size:10.5pt;line-height:1.65;margin:0}
    h1{font-size:20pt;color:#0b3d6b;border-bottom:2px solid #0b3d6b;padding-bottom:6px;margin:0 0 14px}
    h2{font-size:14pt;color:#0b3d6b;margin:18px 0 8px;border-left:4px solid #1a73c7;padding-left:8px}
    h3{font-size:12pt;color:#24476b;margin:14px 0 6px} h4{font-size:11pt;margin:10px 0 4px} p{margin:6px 0}
    table{border-collapse:collapse;width:100%;margin:10px 0;font-size:9pt;page-break-inside:avoid}
    th,td{border:1px solid #9fb3c8;padding:5px 7px;text-align:left;vertical-align:top;word-break:break-word}
    th{background:#e8f1fa;color:#0b3d6b} tr:nth-child(even) td{background:#f7fafd}
    code{background:#f2f4f7;padding:1px 4px;border-radius:3px;font-family:Consolas,monospace;font-size:9pt}
    pre{background:#f6f8fa;border:1px solid #d8e0e8;padding:10px;white-space:pre-wrap;page-break-inside:avoid}
    pre code{background:none;padding:0} blockquote{border-left:3px solid #9fb3c8;margin:8px 0;padding:4px 12px;color:#4a5a6a;background:#fafbfc}
    ul{margin:6px 0;padding-left:22px} li{margin:3px 0} hr{border:none;border-top:1px solid #d8e0e8;margin:16px 0}
    strong{color:#0b3d6b} .cover{text-align:center;padding:4mm 0 6mm} .cover .sub{color:#5a6a7a;font-size:10pt}
    .foot{margin-top:12mm;padding-top:4mm;border-top:1px solid #d8e0e8;color:#7a8794;font-size:8.5pt}
    """

    @classmethod
    def build(cls, title: str, body_html: str) -> str:
        """生成完整 HTML 文档。

        参数 title: 封面标题；body_html: 正文 HTML 片段。
        返回: 完整 HTML 字符串（UTF-8）。
        """
        return (
            '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            f"<title>{html.escape(title)}</title><style>{cls.CSS}</style></head><body>"
            f'<div class="cover"><h1>{html.escape(title)}</h1>'
            '<div class="sub">工业设备故障智能诊断与工单管理 Agent ｜ P0 交付形式补齐</div></div>'
            + body_html
            + '<div class="foot">本 PDF 由 coding/p0_md_to_pdf.py 从同名 Markdown 真实渲染导出；'
              '内容为确定性本地代理口径（*_PROXY），非真实生产环境实测。</div>'
            "</body></html>"
        )


class PdfExporter:
    """调用本机 Edge 无头打印把 HTML 导出为 PDF，并校验真实产物。"""

    def __init__(self, edge: Path = EDGE) -> None:
        """参数 edge: msedge.exe 路径；缺失时导出显式失败，绝不伪造文件。"""
        self.edge = edge

    def export(self, html_text: str, target_pdf: Path) -> dict:
        """把 HTML 文本渲染为 PDF 并写入目标路径。

        参数 html_text: 完整 HTML 文档；target_pdf: 最终 PDF 路径（允许含中文）。
        返回: 含 bytes / pages 的真实产物信息字典。
        """
        if not self.edge.exists():
            raise RuntimeError(f"Edge 不存在，无法导出 PDF: {self.edge}")
        # 中间文件放纯 ASCII 临时目录，规避 Edge 对中文路径的参数解析问题。
        work = Path(tempfile.mkdtemp(prefix="wo6_pdf_"))
        src_html, tmp_pdf = work / "report.html", work / "report.pdf"
        src_html.write_text(html_text, encoding="utf-8")
        args = [str(self.edge), "--headless=new", "--disable-gpu", "--no-first-run",
                "--no-default-browser-check", "--no-pdf-header-footer",
                f"--user-data-dir={work / 'profile'}", "--virtual-time-budget=8000",
                f"--print-to-pdf={tmp_pdf}", src_html.as_uri()]
        proc = subprocess.run(args, capture_output=True, timeout=90,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not tmp_pdf.exists() or tmp_pdf.stat().st_size < 1024:
            raise RuntimeError(f"PDF 未生成或过小 (exit={proc.returncode}): "
                               f"{proc.stderr.decode('utf-8', 'ignore')[:200]}")
        with tmp_pdf.open("rb") as fh:
            if fh.read(4) != b"%PDF":
                raise RuntimeError(f"文件头不是 %%PDF: {tmp_pdf}")
        target_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp_pdf, target_pdf)
        shutil.rmtree(work, ignore_errors=True)
        return self._describe(target_pdf)

    @staticmethod
    def _describe(pdf: Path) -> dict:
        """读取真实字节数与（fitz 可用时的）页数，取不到写 null 而非编造。"""
        info = {"bytes": pdf.stat().st_size, "pages": None}
        try:
            import fitz
            with fitz.open(pdf) as doc:
                info["pages"] = doc.page_count
        except Exception:
            pass
        return info


class ExportCli:
    """批量导出入口：逐份渲染、导出、把真实产物信息落盘 JSON。"""

    def __init__(self, inline=None, blocks=None, doc=None, exporter=None, jobs=JOBS) -> None:
        """依赖注入各组件；默认使用内置实现，便于复现与替换。"""
        self.inline = inline or InlineRenderer()
        self.blocks = blocks or BlockRenderer(self.inline)
        self.doc = doc or HtmlDocument()
        self.exporter = exporter or PdfExporter()
        self.jobs = jobs

    def run(self) -> dict:
        """执行全部导出任务。

        返回: 汇总字典（含 all_ok），并落盘 test/data/p0_pdf_export_result.json。
        """
        results = []
        for src_name, out_name, title in self.jobs:
            src, dst = DESIGN / src_name, DESIGN / out_name
            rec = {"source_md": src_name, "target_pdf": out_name, "title": title}
            try:
                if not src.exists():
                    raise RuntimeError(f"源 Markdown 不存在: {src}")
                body = self.blocks.render(src.read_text(encoding="utf-8"))
                rec.update(self.exporter.export(self.doc.build(title, body), dst))
                rec["status"] = "OK"
            except Exception as exc:
                rec["status"] = "FAILED"
                rec["error"] = str(exc)
            results.append(rec)
            print(f"[{rec['status']}] {out_name} | {rec.get('bytes','-')}B | {rec.get('pages','-')}p | {rec.get('error','')}")
        report = {
            "schema": "p0.pdf_export/v1",
            "engine": "EDGE_HEADLESS_PRINT_TO_PDF",
            "note": "真实导出，非占位；源为同名 Markdown；页数取不到时为 null，不伪造",
            "jobs": results,
            "all_ok": all(r["status"] == "OK" for r in results),
        }
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "p0_pdf_export_result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report


if __name__ == "__main__":
    sys.exit(0 if ExportCli().run()["all_ok"] else 1)
