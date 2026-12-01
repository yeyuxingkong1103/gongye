"""
检索优化前后对比：同一 Golden Set、真实运行 baseline / optimized 两档检索。

输出到 05 工单/优化/：CSV、PNG 对比图、Markdown 说明与两次评测报告路径。
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

import qconfig

OUT = qconfig.WORKORDER_05 / "优化"
QUALITY = qconfig.QUALITY_ROOT
METRICS = [("context_recall", "Context Recall"), ("faithfulness", "Faithfulness"),
           ("answer_relevance", "Answer Relevance")]


def run(profile: str, out_dir: Path) -> Path:
    """调用 eval_gate.py 跑 RAG 模式，返回最新报告 JSON。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "eval_gate.py", "--mode", "rag", "--profile", profile,
           "--out", str(out_dir)]
    log = subprocess.run(cmd, cwd=str(QUALITY), capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    (out_dir / "stdout.log").write_text(log.stdout + "\n" + log.stderr, encoding="utf-8")
    return out_dir


def load_report(out_dir: Path) -> dict:
    """读取门禁最新报告。"""
    return json.loads((out_dir / "gate-latest.json").read_text(encoding="utf-8"))


def main() -> None:
    """执行双档评测并生成对比产物。"""
    OUT.mkdir(parents=True, exist_ok=True)
    base_dir, opt_dir = OUT / "runs" / "baseline", OUT / "runs" / "optimized"
    run("baseline", base_dir)
    run("optimized", opt_dir)
    base, opt = load_report(base_dir), load_report(opt_dir)
    rows = []
    for key, label in METRICS:
        b = base["rag_summary"][key]
        o = opt["rag_summary"][key]
        rows.append({"指标": label, "baseline": b, "optimized": o, "变化": round(o - b, 4)})
    for flag in ("MODEL_MISMATCH", "EVIDENCE_MISSING", "UNSUPPORTED_CLAIM"):
        rows.append({"指标": f"{flag} 次数", "baseline": base["rag_summary"]["flags"].get(flag, 0),
                     "optimized": opt["rag_summary"]["flags"].get(flag, 0),
                     "变化": opt["rag_summary"]["flags"].get(flag, 0) -
                             base["rag_summary"]["flags"].get(flag, 0)})
    _write_csv(rows)
    _plot(rows)
    _write_markdown(base, opt, rows)
    print(json.dumps({"baseline": str(base_dir), "optimized": str(opt_dir),
                      "rows": rows}, ensure_ascii=False, indent=2))


def _write_csv(rows: list) -> None:
    with open(OUT / "optimization_compare.csv", "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["指标", "baseline", "optimized", "变化"])
        writer.writeheader()
        writer.writerows(rows)


def _plot(rows: list) -> None:
    """生成中文对比柱状图（160dpi）。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    metric_rows = rows[:3]
    labels = [r["指标"] for r in metric_rows]
    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.bar([i - 0.18 for i in x], [r["baseline"] * 100 for r in metric_rows], width=0.36,
           label="baseline 检索档", color="#7f8fa6")
    ax.bar([i + 0.18 for i in x], [r["optimized"] * 100 for r in metric_rows], width=0.36,
           label="optimized 检索档", color="#35d0ba")
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylabel("得分（%）")
    ax.set_title("同一 Golden Set 下 RAG 三指标优化前后对比")
    ax.set_ylim(0, 100)
    for i, r in enumerate(metric_rows):
        ax.text(i - 0.18, r["baseline"] * 100 + 1, f"{r['baseline'] * 100:.1f}", ha="center", fontsize=8)
        ax.text(i + 0.18, r["optimized"] * 100 + 1, f"{r['optimized'] * 100:.1f}", ha="center", fontsize=8)
    ax.legend()
    fig.tight_layout()
    fig.savefig(OUT / "optimization_compare.png", dpi=160)
    plt.close(fig)


def _write_markdown(base: dict, opt: dict, rows: list) -> None:
    """生成优化对比 Markdown。"""
    lines = [
        "# 评测优化前后对比（baseline → optimized 检索档）", "",
        "> 两次运行使用同一 Golden Test Set 与同一离线环境（LLM=OFFLINE，SCADA/ERP/EAM=MOCK），"
        "仅切换 04 的 `RETRIEVAL_PROFILE`，指标全部来自真实运行。", "",
        "## 运行方式", "",
        "```bash",
        "python eval_gate.py --mode rag --profile baseline  --out 优化/runs/baseline",
        "python eval_gate.py --mode rag --profile optimized --out 优化/runs/optimized",
        "```", "",
        "## 结果对比", "",
        "| 指标 | baseline | optimized | 变化 |", "|---|---|---|---|",
        *[f"| {r['指标']} | {_fmt(r['baseline'])} | {_fmt(r['optimized'])} | {_fmt_delta(r['变化'])} |"
          for r in rows], "",
        f"![优化前后对比](optimization_compare.png)", "",
        "## 结论", "",
        _conclusion(rows),
        "",
        "## 证据文件", "",
        f"- baseline 报告：`{base['files']['md']}`",
        f"- optimized 报告：`{opt['files']['md']}`",
        "- 逐条结果：`优化/runs/baseline/*-rag-rows.jsonl`、`优化/runs/optimized/*-rag-rows.jsonl`",
        "- 原始 stdout：`优化/runs/*/stdout.log`", "",
        "> 说明：若某项指标未提升，说明该检索档在该指标上无优势；本文件不修饰结果，"
        "直接呈现真实差异，供后续治理参考。", ""]
    (OUT / "评测优化前后对比.md").write_text("\n".join(lines), encoding="utf-8")


def _fmt(v) -> str:
    return f"{v:.4f}" if isinstance(v, float) and v <= 1 else str(v)


def _fmt_delta(v) -> str:
    return f"{v:+.4f}" if isinstance(v, float) else f"{v:+d}" if v else "0"


def _conclusion(rows: list) -> str:
    improved = [r["指标"] for r in rows[:3] if r["变化"] > 0]
    declined = [r["指标"] for r in rows[:3] if r["变化"] < 0]
    parts = []
    if improved:
        parts.append("提升项：" + "、".join(improved))
    if declined:
        parts.append("下降项：" + "、".join(declined))
    return ("；".join(parts) or "两档指标持平") + "。优化档是否上线由质量门禁综合判定。"


if __name__ == "__main__":
    main()
