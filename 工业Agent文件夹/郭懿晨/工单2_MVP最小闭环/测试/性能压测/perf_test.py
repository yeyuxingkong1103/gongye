"""工单02 性能/压力测试：并发压测 MVP 问答，输出 QPS 与时延曲线。

与 JMeter 方案（mvp_answer.jmx）口径一致：相同请求体、相同并发梯度。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单2_MVP最小闭环" / "研发" / "src"
SHOT = ROOT / "工单2_MVP最小闭环" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                         # noqa: E402
from farmind.perf import sweep                  # noqa: E402
from mvp_pipeline import MvpRagPipeline         # noqa: E402

QUERY = "主起升汇川变频器跳红灯报 ERR04，设备启动不了怎么办？"
LEVELS = [1, 2, 4, 8, 16]
TOTAL = 120


def main() -> dict:
    pipe = MvpRagPipeline()
    pipe.build_index()

    def one_answer() -> None:
        pipe.answer(QUERY, top_k=3)

    results = sweep(one_answer, LEVELS, total=TOTAL)
    rows = {c: r.to_dict() for c, r in results.items()}

    # 曲线图
    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单02 MVP 并发-QPS 曲线", SHOT / "04_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS,
                   {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                    "p95": [rows[c]["p95_ms"] for c in LEVELS],
                    "p99": [rows[c]["p99_ms"] for c in LEVELS]},
                   "工单02 MVP 并发-时延曲线", SHOT / "05_并发时延曲线.png",
                   xlabel="并发数", ylabel="时延(ms)")

    report = {"工单": "工单02", "query": QUERY, "levels": rows}
    out = Path(__file__).resolve().parent / "perf_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    # 生成 Markdown 报告
    lines = ["# 工单02 性能压测报告（MVP）\n",
             f"- 测试接口：MvpRagPipeline.answer（等价 JMeter POST /api/mvp/answer）",
             f"- 请求负载：每次 {TOTAL} 请求，并发梯度 {LEVELS}\n",
             "| 并发 | QPS | 成功率 | p50(ms) | p95(ms) | p99(ms) |",
             "|---|---|---|---|---|---|"]
    for c in LEVELS:
        r = rows[c]
        lines.append(f"| {c} | {r['qps']} | {r['success_rate']*100:.1f}% | "
                     f"{r['p50_ms']} | {r['p95_ms']} | {r['p99_ms']} |")
    lines.append("\n> 说明：Mock LLM 下时延主要来自检索与 IO 组装；接入真实 vLLM 后 "
                 "瓶颈转移至推理（见工单08 压测）。")
    (Path(__file__).resolve().parent / "压测报告.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
