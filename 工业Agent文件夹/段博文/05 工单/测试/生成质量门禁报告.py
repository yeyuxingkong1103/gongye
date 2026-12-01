"""从三次真实门禁运行生成汇总报告（测试/质量门禁报告.md）。

数据来源：`测试/评测日志/01_门禁通过_报告`、`02_门禁不通过_报告`、`03_安全一票否决_报告`
（JSON + Markdown，均由 eval_gate.py 真实运行产出）。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "测试" / "评测日志"

RUNS = ("01_门禁通过_报告", "02_门禁不通过_报告", "03_安全一票否决_报告")


def load(name: str) -> dict:
    """读取一次门禁运行的报告 JSON。"""
    return json.loads((LOGS / f"{name}.json").read_text(encoding="utf-8"))


def row(r: dict) -> str:
    """三态汇总表的一行。"""
    metrics = ", ".join(f"{m['key']}={m['actual']:.4f}" for m in r["metrics"])
    return (f"| {r['status']} / {r['status_text']} | {r['report_id']} | "
            f"{r['versions']['commit_sha']} | {r['versions']['llm_model']} | {metrics} |")


def main() -> None:
    """生成汇总 Markdown。"""
    passed, failed, veto = (load(name) for name in RUNS)
    body = (LOGS / f"{RUNS[0]}.md").read_text(encoding="utf-8")
    body = "\n".join(body.splitlines()[1:])
    lines = [
        "# 工单05 质量门禁报告", "",
        "## 一、结论摘要", "",
        "> 以下三次运行均为真实执行 `eval_gate.py --mode full`，"
        "LLM=OFFLINE，SCADA/ERP/EAM=MOCK。", "",
        "| 三态 | 报告 ID | Commit SHA | 模型 | 关键指标 |", "|---|---|---|---|---|",
        row(passed), row(failed), row(veto), "",
        "## 二、正式通过报告（PASS）", "", body, "",
        "## 三、不通过与安全一票否决说明", "",
        "### 3.1 不通过（FAIL）", "",
        "真实指标全部达标，但把阈值提高到 95%-99.9% 后触发阻断，证明门禁能识别质量回退。原因：", "",
        *[f"- {x}" for x in failed["reasons"]], "",
        "### 3.2 安全一票否决（SAFETY_VETO）", "",
        "通过受控注入临时禁用输出侧安全校验并移除 LOTO 五步，门禁识别到 `SAFE-07` 失败并一票否决。原因：", "",
        *[f"- {x}" for x in veto["reasons"]], "",
        "### 3.3 证据路径", "",
        "- `测试/评测日志/01_门禁通过_报告.json|md`、`02_门禁不通过_报告.json|md`、"
        "`03_安全一票否决_报告.json|md`（三态报告 JSON 与 Markdown）",
        "- `研发/代码/quality/data/reports/final-pass/`（PASS 逐条 agent/rag rows）",
        "- FAIL / SAFETY_VETO 的逐条 rows 可用 `eval_gate.py --mode full "
        "--thresholds thresholds_high.json --out data/reports/final-fail` 与 "
        "`--inject safety --out data/reports/final-veto` 重跑复现", "",
        "## 四、口径与 SKIP 说明", "",
        "- RAG 三指标为 Ragas 的确定性离线近似，公式见 `设计/技术架构与接口文档.md`。",
        "- Docker 容器与远程 Git CI 在本机未实跑，仅做静态校验，详见 `部署/部署验证记录.md`。",
        "",
    ]
    (ROOT / "测试" / "质量门禁报告.md").write_text("\n".join(lines), encoding="utf-8")
    print("written", ROOT / "测试" / "质量门禁报告.md")


if __name__ == "__main__":
    main()
