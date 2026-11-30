"""工单6 性能压测：诊断 Agent 端到端 QPS/时延。"""
from __future__ import annotations
import json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单6_故障诊断Agent" / "研发" / "src"
SHOT = ROOT / "工单6_故障诊断Agent" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                        # noqa: E402
from farmind.perf import sweep                 # noqa: E402
from diagnosis_agent import DiagnosisAgent     # noqa: E402

QUERY = "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件"
LEVELS = [1, 4, 8, 16]
TOTAL = 40


def main() -> dict:
    agent = DiagnosisAgent()

    def one():
        agent.run(QUERY, session_id="PERF")

    results = sweep(one, LEVELS, total=TOTAL)
    rows = {c: results[c].to_dict() for c in LEVELS}

    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单6 诊断Agent 并发-QPS 曲线", SHOT / "07_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS, {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                            "p95": [rows[c]["p95_ms"] for c in LEVELS]},
                   "工单6 诊断Agent 并发-时延曲线", SHOT / "08_并发时延曲线.png",
                   xlabel="并发数", ylabel="ms")

    # 冷启动 vs 缓存热
    a2 = DiagnosisAgent()
    t0 = time.perf_counter(); a2.run(QUERY, session_id="COLD"); cold = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter(); a2.run(QUERY, session_id="WARM"); warm = (time.perf_counter() - t0) * 1000
    viz.bar_chart(["冷启动(ms)", "缓存热(ms)"], [cold, warm],
                  "工单6 冷/热诊断时延", SHOT / "09_冷热时延.png", ylabel="ms", color="#F79F1F")

    report = {"levels": rows, "cold_ms": round(cold, 2), "warm_ms": round(warm, 2)}
    (Path(__file__).resolve().parent / "perf_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"levels": {c: {"qps": rows[c]["qps"], "p95_ms": rows[c]["p95_ms"]} for c in LEVELS},
                      "cold_ms": report["cold_ms"], "warm_ms": report["warm_ms"]},
                     ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
