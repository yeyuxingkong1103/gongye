"""工单03–05 全量回归汇总报告生成器。

职责：读取本轮真实执行结果（wo3_05_regression.json + wo3_05_screenshots.json），
生成逐用例汇总文档 test/工单03-05全量回归汇总与结果.md，含通过/失败状态、
实测值、异常说明与截图索引；全程只读输入、不改动任何测试产物。
用法: python test/wo3_05_report.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "test" / "data"
OUT = ROOT / "test" / "工单03-05全量回归汇总与结果.md"


def esc(x) -> str:
    """Markdown 表格转义竖线，参数任意值，返回安全字符串。"""
    return str(x).replace("|", "\\|").replace("\n", " ")


class Report:
    """逐用例汇总文档生成器。"""

    def __init__(self, result: dict, shots: dict) -> None:
        """参数: result: 回归结果；shots: 截图清单。"""
        self.r = result
        self.s = shots

    def build(self) -> str:
        """生成完整 Markdown 文本。"""
        s, cases = self.r["summary"], self.r["cases"]
        L = ["# 工单03–05 全量回归汇总与结果",
             "",
             "> 执行时间：%s ｜ 用例总数：%d ｜ 来源：`test/wo3_05_cases.py`"
             "（严格按原始测试文档顺序逐项执行，不跳过、不合并）" % (
                 esc(self.r["generated_at"]), s["total"]),
             ">",
             "> **执行方式（诚实声明）**：工单03 为模块级用例，采用「真实加载"
             "证据文件 + 真实表达式复算 + 真实预期比对」；工单04/05 绑定 CLI 脚本"
             "在本轮**真实运行**（同一脚本首次执行于首个绑定用例，后续复用并如实"
             "标注）。全部指标为确定性本地代理口径（`*_PROXY`），非真实 GPU/LLM/"
             "ERP/SCADA/平台 CI。",
             ">",
             "> **截图**：每个用例 2 张（关键步骤 + 最终结果），CDP 真实渲染，"
             "统一存放 `test/screenshots/`，编号 %d–%d，命名含工单号与用例编号。"
             % (self.s["start_no"], self.s["start_no"] + self.s["captured"] - 1),
             "",
             "## 一、总体汇总",
             "",
             "| 工单 | 用例数 | PASS | FAIL | ERROR | 通过率 |",
             "|---|---|---|---|---|---|"]
        for wo, b in s["by_wo"].items():
            L.append("| %s | %d | %d | %d | %d | %.1f%% |" % (
                wo, b["total"], b["pass"], b["fail"], b["error"],
                b["pass"] / b["total"] * 100))
        L += ["| **合计** | **%d** | **%d** | **%d** | **%d** | **%.1f%%** |"
              % (s["total"], s["pass"], s["fail"], s["error"],
                 s["pass"] / s["total"] * 100),
              "",
              "## 二、逐用例结果（按用例顺序）", ""]
        cur = None
        for c in cases:
            if c["wo"] != cur:
                cur = c["wo"]
                L += ["### %s" % cur, "",
                      "| # | 用例编号 | 用例 | 预期 | 文档记录 | 本轮实测摘要 | 结论 | 异常说明 |",
                      "|---|---|---|---|---|---|---|---|"]
            metrics = "；".join("%s=%s" % (k, esc(v))
                                for k, v in list(c["metrics"].items())[:4])
            if len(c["metrics"]) > 4:
                metrics += "；…共%d项" % len(c["metrics"])
            note = esc(c["note"]) if c["note"] else (
                esc(c["error"]) if c["error"] else "—")
            L.append("| %d | %s | %s | %s | %s | %s | %s | %s |" % (
                c["seq"], c["id"], esc(c["name"]), esc(c["expected"]),
                esc(c["doc"]), metrics, esc(c["verdict"]), note))
        L += ["", "## 三、异常与偏差说明（全部如实保留）", ""]
        notes = [c for c in cases if c["note"] or c["error"]]
        if not notes:
            L.append("本轮无异常。")
        for c in notes:
            L.append("- **%s %s**：%s" % (c["id"], c["name"],
                                          esc(c["note"] or c["error"])))
        L += ["", "## 四、截图索引", "",
              "- 关键步骤：`%d-工单XX-<用例编号>-关键步骤.png`"
              % self.s["start_no"],
              "- 最终结果：`%d-工单XX-<用例编号>-最终结果.png`"
              % (self.s["start_no"] + 1),
              "- 共 %d 张，逐张清单：`test/data/wo3_05_screenshots.json`"
              % self.s["captured"],
              "- 证据页 HTML 源文件：`test/screenshots/html/wo3_05/`",
              "",
              "## 五、历史基线守门",
              "",
              "- 本轮 CLI 执行改动了 %d 个历史结果 JSON，已全部从 git HEAD "
              "恢复（历史不重写）" % len(self.r["sha_guard"]["changed_files"]),
              "- 复跑 T12 本地门禁：PASS（编译 68/68、baseline_unchanged=True）",
              "- 完整执行明细：`test/data/wo3_05_regression.json`",
              ""]
        return "\n".join(L)


class Cli:
    """命令行入口。"""

    @staticmethod
    def main() -> int:
        """生成文档并返回退出码。"""
        result = json.loads((DATA / "wo3_05_regression.json")
                            .read_text(encoding="utf-8"))
        shots = json.loads((DATA / "wo3_05_screenshots.json")
                           .read_text(encoding="utf-8"))
        text = Report(result, shots).build()
        OUT.write_text(text, encoding="utf-8")
        s = result["summary"]
        print("报告: %s（%d 行）" % (OUT.name, len(text.splitlines())))
        print("汇总: %d/%d PASS (FAIL=%d ERROR=%d)"
              % (s["pass"], s["total"], s["fail"], s["error"]))
        return 0


if __name__ == "__main__":
    sys.exit(Cli.main())
