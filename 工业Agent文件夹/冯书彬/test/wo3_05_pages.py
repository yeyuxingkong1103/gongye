"""工单03–05 全量回归证据页与真实 CDP 截图。

职责：
    1) 读取 test/data/wo3_05_regression.json（本轮 76 用例真实执行结果）；
    2) 每个用例生成 2 张中文证据页 HTML：关键步骤 / 最终结果；
    3) 用本机 Edge + CDP 逐页真实渲染截图，统一存放 test/screenshots，
       文件名含「工单号 + 用例编号 + 步骤/结果」，编号 140 起不与历史覆盖。
用法: python test/wo3_05_pages.py [起始编号]
输出: test/screenshots/<编号>-工单XX-<用例编号>-关键步骤.png 等 ×152
"""
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test"))
from runtime_screenshots import RuntimeShots  # noqa: E402
from wo3_05_cases import DATA  # noqa: E402

SHOTS = ROOT / "test" / "screenshots"
HTML_DIR = SHOTS / "html" / "wo3_05"
RESULT = DATA / "wo3_05_regression.json"

CSS = """
body{margin:0;padding:26px 30px;background:#f5f7fb;color:#1b2436;
 font-family:'Microsoft YaHei','Segoe UI',sans-serif;font-size:14px}
h1{font-size:22px;margin:0 0 6px;color:#12305e}
.sub{color:#5a6a85;font-size:13px;margin-bottom:18px}
.card{background:#fff;border:1px solid #dfe6f0;border-radius:10px;
 padding:16px 18px;margin-bottom:14px}
.grid{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:14px}
.metric{flex:1;min-width:150px;background:#fff;border:1px solid #dfe6f0;
 border-radius:10px;padding:12px 14px}
.metric .k{color:#5a6a85;font-size:12px}
.metric .v{font-size:22px;font-weight:700;color:#12305e;margin-top:4px}
table{width:100%;border-collapse:collapse;background:#fff}
th,td{border:1px solid #dfe6f0;padding:8px 10px;text-align:left;
 vertical-align:top;font-size:13px}
th{background:#eef3fb;color:#12305e;font-weight:600}
tr:nth-child(even) td{background:#fafbfe}
.tag{display:inline-block;padding:2px 9px;border-radius:11px;
 font-size:12px;font-weight:600}
.ok{background:#e3f4e9;color:#177245}
.bad{background:#fdeaea;color:#b42318}
.warn{background:#fff4dd;color:#8a5b00}
.info{background:#e8eefb;color:#21418b}
.note{background:#fff8e6;border-left:4px solid #e0a800;
 padding:10px 14px;font-size:13px;color:#5c4400}
code{font-family:Consolas,monospace;font-size:12px;color:#334}
.foot{color:#8492a8;font-size:12px;margin-top:10px}
"""


def esc(x) -> str:
    """HTML 转义，参数任意值，返回安全字符串。"""
    return html.escape(str(x), quote=True)


def page(title: str, sub: str, body: str) -> str:
    """拼装完整 HTML 文档，返回字符串。"""
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<style>" + CSS + "</style></head><body>"
            "<h1>" + esc(title) + "</h1><div class='sub'>" + esc(sub) +
            "</div>" + body + "<div class='foot'>工单03–05 全量回归 · "
            "本页数据来自本轮真实执行结果 test/data/wo3_05_regression.json"
            "</div></body></html>")


class EvidencePages:
    """为单个用例生成两张证据页 HTML。"""

    def __init__(self, out_dir: Path = HTML_DIR) -> None:
        """参数: out_dir: HTML 输出目录。"""
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _tag(ok: bool, yes: str = "通过", no: str = "未通过") -> str:
        """返回状态徽章 HTML。"""
        return "<span class='tag %s'>%s</span>" % (
            "ok" if ok else "bad", yes if ok else no)

    def steps_page(self, c: dict) -> Path:
        """生成「关键步骤」页，返回 HTML 路径。"""
        rows = "".join(
            "<tr><td>%d</td><td>%s</td><td>%s</td><td><code>%s</code></td></tr>"
            % (i, esc(s["name"]), self._tag(s["ok"], "完成", "异常"),
               esc(s["detail"]))
            for i, s in enumerate(c["steps"], 1))
        cards = ("<div class='grid'>"
                 "<div class='metric'><div class='k'>用例编号</div><div class='v'>%s</div></div>"
                 "<div class='metric'><div class='k'>所属工单</div><div class='v'>%s</div></div>"
                 "<div class='metric'><div class='k'>执行序号</div><div class='v'>%d / 76</div></div>"
                 "<div class='metric'><div class='k'>本用例结论</div><div class='v'>%s</div></div>"
                 "</div>" % (esc(c["id"]), esc(c["wo"]), c["seq"], esc(c["verdict"])))
        body = (cards + "<div class='card'><h2>测试步骤（按顺序逐项执行）</h2>"
                "<table><tr><th>#</th><th>步骤</th><th>状态</th><th>真实输出</th></tr>"
                + rows + "</table></div>"
                "<div class='card'><b>证据文件：</b><code>%s</code><br>"
                "<b>执行入口：</b><code>%s</code><br>"
                "<b>预期：</b>%s</div>"
                % (esc(", ".join(c["evidence"])),
                   esc(c["cli"] or "模块级真实数据复算（无独立 CLI）"),
                   esc(c["expected"])))
        p = self.out / ("%s-关键步骤.html" % c["id"])
        p.write_text(page("%s %s · 关键步骤" % (c["wo"], c["name"]),
                          "%s ｜ 用例编号 %s ｜ 按用例顺序逐项执行" % (
                              c["section"], c["id"]), body), encoding="utf-8")
        return p

    def result_page(self, c: dict) -> Path:
        """生成「最终结果」页，返回 HTML 路径。"""
        rows = "".join("<tr><td>%s</td><td><b>%s</b></td></tr>"
                       % (esc(k), esc(v)) for k, v in c["metrics"].items())
        cards = ("<div class='grid'>"
                 "<div class='metric'><div class='k'>判定结果</div><div class='v'>%s</div></div>"
                 "<div class='metric'><div class='k'>实测指标数</div><div class='v'>%d</div></div>"
                 "<div class='metric'><div class='k'>步骤数</div><div class='v'>%d</div></div>"
                 "<div class='metric'><div class='k'>异常说明</div><div class='v'>%s</div></div>"
                 "</div>" % (esc(c["verdict"]), len(c["metrics"]),
                             len(c["steps"]), "有" if c["note"] else "无"))
        note = ("<div class='note'><b>异常 / 诚实边界：</b>%s</div>"
                % esc(c["note"])) if c["note"] else ""
        err = ("<div class='note'><b>执行异常：</b>%s</div>" % esc(c["error"])
               ) if c["error"] else ""
        # 模板与数据分离：% 只作用于纯字面量模板，避免实测值中的百分号
        # 或大括号破坏格式化（rows/note/err 均在格式化之后拼接）。
        head = ("<div class='card'><h2>预期 vs 实测</h2><table>"
                "<tr><th>验收预期（原始文档）</th><td>%s</td></tr>"
                "<tr><th>文档记录实测值</th><td>%s</td></tr>"
                "<tr><th>本轮实测指标</th><td>%d 项，见下表</td></tr>"
                "<tr><th>判定表达式</th><td><code>%s</code></td></tr>"
                "</table></div>") % (esc(c["expected"]), esc(c["doc"]),
                                     len(c["metrics"]), esc(c["check"]))
        body = (cards + head + "<div class='card'><h2>本轮真实实测值</h2>"
                "<table><tr><th>指标</th><th>实测值</th></tr>" + rows +
                "</table></div>" + note + err)
        p = self.out / ("%s-最终结果.html" % c["id"])
        p.write_text(page("%s %s · 最终结果" % (c["wo"], c["name"]),
                          "%s ｜ 用例编号 %s ｜ 本轮真实执行" % (
                              c["section"], c["id"]), body), encoding="utf-8")
        return p

    def build_all(self, cases: list) -> list:
        """为全部用例生成页面，返回 (html路径, 截图标签, 等待表达式) 列表。"""
        pages = []
        for c in cases:
            for kind, maker in (("关键步骤", self.steps_page),
                                ("最终结果", self.result_page)):
                p = maker(c)
                label = "%s-%s-%s" % (c["wo"], c["id"], kind)
                pages.append((str(p), label,
                              "!!document.querySelector('.wrap table, table')"))
        return pages


class ShotBatch:
    """分批 CDP 截图，避免单浏览器会话过长，并落盘截图清单。"""

    def __init__(self, start: int, port: int = 9253,
                 batch: int = 38) -> None:
        """参数: start: 起始编号；port: CDP 端口；batch: 每批页数。"""
        self.start, self.port, self.batch = start, port, batch

    def run(self, pages: list) -> dict:
        """逐批真实渲染，返回汇总 dict。"""
        SHOTS.mkdir(parents=True, exist_ok=True)
        shots, errors = [], []
        for i in range(0, len(pages), self.batch):
            chunk = pages[i:i + self.batch]
            r = RuntimeShots(SHOTS, self.start + i, self.port).run(chunk)
            shots.extend(r["shots"])
            errors.extend(r["errors"])
            print("batch %d-%d: %d 张, errors=%d" % (
                i + 1, min(i + self.batch, len(pages)),
                len(r["shots"]), len(r["errors"])))
        out = {"start_no": self.start, "expected": len(pages),
               "captured": len(shots), "errors": errors, "shots": shots,
               "passed": not errors and len(shots) == len(pages)
               and all(s["bytes"] > 8000 for s in shots)}
        (DATA / "wo3_05_screenshots.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return out


class Cli:
    """命令行入口：生成证据页并批量截图。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv: [脚本, 起始编号?]。返回退出码。"""
        start = int(argv[1]) if len(argv) > 1 else 140
        data = json.loads(RESULT.read_text(encoding="utf-8"))
        cases = data["cases"]
        pages = EvidencePages().build_all(cases)
        print("证据页 HTML = %d, 用例 = %d" % (len(pages), len(cases)))
        r = ShotBatch(start).run(pages)
        print(json.dumps({"passed": r["passed"], "captured": r["captured"],
                          "errors": r["errors"]}, ensure_ascii=False))
        return 0 if r["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
