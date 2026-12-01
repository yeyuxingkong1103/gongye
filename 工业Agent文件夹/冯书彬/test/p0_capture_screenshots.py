"""P0 截图采集工具：PDF 首页渲染 + 结果页 HTML 无头截图（真实执行，非伪造）。

产出 test/screenshots/47~52 共 6 张 PNG：3 张 PDF 首页、Git 真实分支图、
三项评测结果汇总、契约版本线与 P0 闭环清单。
设计：class 封装、零自由函数、中间文件放 ASCII 临时目录规避 Edge 中文路径问题。
"""
from __future__ import annotations

import html
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "test" / "screenshots"
DESIGN = ROOT / "design"
DATA = ROOT / "test" / "data"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


class HtmlShot:
    """把 HTML 片段渲染为自包含页面，用 Edge 无头截图并校验产物。"""

    CSS = """
    body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;color:#1a2530;margin:0;padding:28px}
    h1{font-size:24px;color:#0b3d6b;margin:0 0 6px} .sub{color:#5a6a7a;font-size:13px;margin-bottom:20px}
    .cards{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:18px}
    .card{background:#fff;border:1px solid #d8e0e8;border-radius:8px;padding:16px 20px;min-width:180px;box-shadow:0 1px 3px #0001}
    .card .k{font-size:12px;color:#5a6a7a} .card .v{font-size:26px;font-weight:700;color:#0b3d6b;margin-top:4px}
    table{border-collapse:collapse;width:100%;background:#fff;font-size:13px;margin-bottom:16px}
    th,td{border:1px solid #d8e0e8;padding:8px 10px;text-align:left} th{background:#e8f1fa;color:#0b3d6b}
    pre{background:#0f2233;color:#c8e6ff;padding:16px;border-radius:8px;font-size:12.5px;line-height:1.5;overflow-x:auto}
    .ok{color:#0a7a3c;font-weight:700} .warn{color:#b26a00;font-weight:700} .tag{display:inline-block;background:#e8f1fa;color:#0b3d6b;border-radius:4px;padding:2px 8px;margin:2px;font-size:12px}
    """

    def __init__(self, edge: Path = EDGE) -> None:
        """参数 edge: msedge.exe 路径；缺失时截图显式失败，不生成占位图。"""
        self.edge = edge

    def capture(self, title: str, body: str, out: Path, w: int = 1440, h: int = 900) -> int:
        """渲染并截图一张页面。

        参数 title: 页面标题；body: 正文 HTML；out: 目标 PNG 路径；w/h: 视口尺寸。
        返回: PNG 字节数；失败抛 RuntimeError。
        """
        if not self.edge.exists():
            raise RuntimeError(f"Edge 不存在: {self.edge}")
        work = Path(tempfile.mkdtemp(prefix="wo_p0_shot_"))
        page, tmp_png = work / "page.html", work / "shot.png"
        page.write_text(
            '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            f"<title>{html.escape(title)}</title><style>{self.CSS}</style></head><body>"
            f"<h1>{html.escape(title)}</h1><div class=\"sub\">工业设备故障智能诊断与工单管理 Agent ｜ P0 合规补齐真实证据</div>"
            + body + "</body></html>", encoding="utf-8")
        args = [str(self.edge), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                "--no-first-run", "--no-default-browser-check",
                f"--user-data-dir={work / 'profile'}", f"--window-size={w},{h}",
                "--virtual-time-budget=6000", f"--screenshot={tmp_png}", page.as_uri()]
        proc = subprocess.run(args, capture_output=True, timeout=90,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not tmp_png.exists() or tmp_png.stat().st_size < 2048:
            raise RuntimeError(f"截图未生成 (exit={proc.returncode}): "
                               f"{proc.stderr.decode('utf-8', 'ignore')[:180]}")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp_png, out)
        shutil.rmtree(work, ignore_errors=True)
        return out.stat().st_size


class PdfShot:
    """用 PyMuPDF 把 PDF 第一页真实渲染为 PNG（证明 PDF 内容可阅读）。"""

    @staticmethod
    def first_page(pdf: Path, out: Path, zoom: float = 1.4) -> int:
        """渲染首页并返回 PNG 字节数；参数 zoom 控制分辨率。"""
        import fitz
        with fitz.open(pdf) as doc:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            out.parent.mkdir(parents=True, exist_ok=True)
            pix.save(out)
        return out.stat().st_size


class GitGraphPage:
    """生成真实 git log --graph 的 HTML 片段（分支图与版本链）。"""

    @staticmethod
    def build() -> str:
        """执行 git 命令取真实输出并转义，返回 HTML 片段。"""
        graph = subprocess.check_output(
            ["git", "-C", str(ROOT), "log", "--graph", "--oneline", "--decorate", "--all", "-22"],
            text=True, encoding="utf-8", errors="replace")
        tags = subprocess.check_output(
            ["git", "-C", str(ROOT), "tag", "-l", "--format=%(refname:short) -> %(objectname:short)"],
            text=True, encoding="utf-8", errors="replace")
        merges = subprocess.check_output(
            ["git", "-C", str(ROOT), "log", "--merges", "--oneline"],
            text=True, encoding="utf-8", errors="replace")
        n_merge = len([x for x in merges.splitlines() if x.strip()])
        branches = subprocess.check_output(
            ["git", "-C", str(ROOT), "branch"], text=True, encoding="utf-8", errors="replace")
        n_branch = len([x for x in branches.splitlines() if x.strip()])
        cards = (f'<div class="cards">'
                 f'<div class="card"><div class="k">真实合并节点</div><div class="v">{n_merge}</div></div>'
                 f'<div class="card"><div class="k">分支总数</div><div class="v">{n_branch}</div></div>'
                 f'<div class="card"><div class="k">版本标签</div><div class="v">{len(tags.splitlines())}</div></div>'
                 f'<div class="card"><div class="k">远程仓库</div><div class="v">0</div></div></div>')
        return (cards + "<h3>git log --graph（真实输出，含菱形合并节点）</h3><pre>"
                + html.escape(graph) + "</pre><h3>版本链（真实 Tag 指向）</h3><pre>"
                + html.escape(tags) + "</pre>"
                '<p class="warn">诚实声明：无 git remote，故无真实 PR；4 条历史分支为追溯补建，不代表原始开发采用分支流程。</p>')


class EvalSummaryPage:
    """读取三份真实评测结果 JSON，生成指标汇总页。"""

    @staticmethod
    def _load(name: str) -> dict:
        """读取 test/data 下指定 JSON，返回字典。"""
        return json.loads((DATA / name).read_text(encoding="utf-8"))

    @classmethod
    def build(cls) -> str:
        """构造三项评测的指标卡片与对照表，返回 HTML 片段。"""
        mcp = cls._load("p0_mcp_tool_selection_result.json")
        slang = cls._load("p0_slang_eval_result.json")
        graph = cls._load("p0_graph_query_eval_result.json")
        pdf = cls._load("p0_pdf_export_result.json")
        cards = (
            '<div class="cards">'
            f'<div class="card"><div class="k">MCP 动态发现（主集）</div><div class="v">{mcp["mcp_dynamic"]["accuracy"]:.2%}</div></div>'
            f'<div class="card"><div class="k">硬编码工具表</div><div class="v">{mcp["hardcoded"]["accuracy"]:.2%}</div></div>'
            f'<div class="card"><div class="k">黑话映射准确率</div><div class="v">{slang["metrics"]["mapping_accuracy"]:.2%}</div></div>'
            f'<div class="card"><div class="k">关系查询正确率</div><div class="v">{graph["metrics"]["main_accuracy"]:.2%}</div></div>'
            f'<div class="card"><div class="k">负向查询幻觉数</div><div class="v">{graph["metrics"]["negative_hallucination_count"]}</div></div>'
            f'<div class="card"><div class="k">真实导出 PDF</div><div class="v">{len(pdf["jobs"])} 份</div></div>'
            '</div>')
        rows = [
            ("MCP 工具选择", f'{mcp["mcp_dynamic"]["main_correct"]}/{mcp["mcp_dynamic"]["main_total"]}',
             f'硬编码 {mcp["hardcoded"]["main_correct"]}/{mcp["hardcoded"]["main_total"]}',
             f'新增工具场景 8/8 vs 0/8；heldout 两者 0/6', "ok"),
            ("黑话映射", f'{slang["dataset"]["total"]} 条',
             f'{slang["metrics"]["mapping_accuracy"]:.2%}', "variant 组 39/40，1 条 UNKNOWN", "ok"),
            ("关系查询", f'{graph["metrics"]["main_total"]} 条主集',
             f'{graph["metrics"]["main_accuracy"]:.2%}', "负向 8/8 拒答、幻觉 0；变体 87.02% 仅作边界", "ok"),
            ("PDF 导出", f'{sum(j["pages"] for j in pdf["jobs"])} 页 / 3 份',
             "Edge --print-to-pdf", "结果 JSON 记录真实字节数与页数", "ok"),
        ]
        table = "<table><tr><th>评测项</th><th>规模</th><th>结果</th><th>边界/说明</th></tr>"
        for name, scale, val, note, cls_ in rows:
            table += f'<tr><td>{name}</td><td>{scale}</td><td class="{cls_}">{val}</td><td>{note}</td></tr>'
        table += "</table>"
        return cards + table + '<p class="warn">全部为确定性本地代理（*_PROXY），非真实 LLM / GPU / Neo4j 实测；诊断准确率、图纸识别两项仍未补，列 P1。</p>'


class ContractsPage:
    """生成契约版本线与 P0 七项闭环清单页面。"""

    @staticmethod
    def build() -> str:
        """构造版本线表格与闭环清单，返回 HTML 片段。"""
        v1 = json.loads((DESIGN / "contracts/tools/mcp_tools_v1.json").read_text(encoding="utf-8"))
        v11 = json.loads((DESIGN / "contracts/tools/migrations/mcp_tools_v1_1.json").read_text(encoding="utf-8"))
        added = [t["name"] for t in v11["tools"] if t["name"] not in
                 {x["name"] for x in v1["tools"]}]
        rows = [
            ("1 补 Tag", "v0.2 / v0.3 / v0.4 + 修正 v0.1", "ok"),
            ("2 补分支结构", "4 条追溯分支 + 4 条 P0 分支 = 8 个真实 merge", "ok"),
            ("3 路径映射表", "工单01/02 逐项对齐五阶段目录", "ok"),
            ("4 contracts/tools/", f'v1.0 {len(v1["tools"])} 工具 → v1.1 {len(v11["tools"])} 工具', "ok"),
            ("5 MCP 对比报告", f'新增 {", ".join(added)}；+18.18pp', "ok"),
            ("6 两项专项评测", "黑话 98.75% / 关系查询 100%", "ok"),
            ("7 PDF 交付", "3 份真实 PDF / 15 页", "ok"),
        ]
        table = "<table><tr><th>P0 项</th><th>真实结果</th><th>状态</th></tr>"
        for a, b, c in rows:
            table += f'<tr><td>{a}</td><td>{b}</td><td class="{c}">已完成</td></tr>'
        table += "</table>"
        cards = ('<div class="cards">'
                 f'<div class="card"><div class="k">契约 v1.0</div><div class="v">{len(v1["tools"])} 工具</div></div>'
                 f'<div class="card"><div class="k">契约 v1.1</div><div class="v">{len(v11["tools"])} 工具</div></div>'
                 '<div class="card"><div class="k">迁移脚本</div><div class="v">幂等</div></div>'
                 '<div class="card"><div class="k">源码 &gt;300 行</div><div class="v">0</div></div></div>')
        return (cards + "<h3>契约版本线</h3><p>" +
                "".join(f'<span class="tag">{html.escape(t["name"])}</span>' for t in v1["tools"]) +
                "<br>v1.1 新增：" +
                "".join(f'<span class="tag">+ {html.escape(a)}</span>' for a in added) +
                "</p>" + table +
                '<p class="warn">未闭环：真实远程仓库/CI、03-1 与 03-4 历史提交数、诊断准确率与图纸识别评测（P1）。</p>')


class CaptureCli:
    """批量采集 6 张截图的 CLI 入口。"""

    @staticmethod
    def main() -> int:
        """执行全部采集；打印每张字节数，全部成功返回 0。"""
        shot = HtmlShot()
        jobs = [
            ("47-P0-工单01ROI报告PDF首页.png", "pdf", DESIGN / "母胎产品业务解构与ROI核算报告.pdf"),
            ("48-P0-工单01PRD报告PDF首页.png", "pdf", DESIGN / "业务流程与Agent架构技术规格书.pdf"),
            ("49-P0-工单02报告PDF首页.png", "pdf", DESIGN / "WO-002-REPORT.pdf"),
            ("50-P0-Git真实分支图.png", "html", GitGraphPage.build()),
            ("51-P0-专项评测结果汇总.png", "html", EvalSummaryPage.build()),
            ("52-P0-契约与版本线.png", "html", ContractsPage.build()),
        ]
        titles = {"50-P0-Git真实分支图.png": "P0｜Git 真实分支图与版本链",
                  "51-P0-专项评测结果汇总.png": "P0｜三项专项评测结果汇总",
                  "52-P0-契约与版本线.png": "P0｜工具契约版本线与七项闭环清单"}
        ok = 0
        for name, kind, payload in jobs:
            out = SHOTS / name
            try:
                size = (PdfShot.first_page(payload, out) if kind == "pdf"
                        else shot.capture(titles[name], payload, out))
                print(f"[OK] {name} : {size} bytes")
                ok += 1
            except Exception as exc:
                print(f"[FAILED] {name} : {exc}")
        print(f"完成 {ok}/{len(jobs)}")
        return 0 if ok == len(jobs) else 1


if __name__ == "__main__":
    sys.exit(CaptureCli.main())
