"""工单9 性能压测：Trace 查询 QPS + 评测门禁耗时。"""
from __future__ import annotations
import json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单9_全链路监控与质量门禁" / "研发" / "src"
WO6 = ROOT / "工单6_故障诊断Agent" / "研发" / "src"
SHOT = ROOT / "工单9_全链路监控与质量门禁" / "测试" / "截图"
for p in (str(ROOT), str(SRC), str(WO6)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                        # noqa: E402
from farmind.perf import sweep                 # noqa: E402
from monitor import TraceStore                 # noqa: E402

LEVELS = [1, 4, 8, 16, 32]
TOTAL = 200


def main() -> dict:
    ts = TraceStore()
    for i in range(300):
        ts.save({"trace_id": f"T{i}", "total_duration_ms": 40.0,
                 "spans": [{"node": "retrieve", "duration_ms": 20.0, "status": "OK"},
                           {"node": "llm", "duration_ms": 20.0, "status": "OK"}]},
                device_id=f"DEV-{i % 10}", fault_code="ERR04", confidence=0.9)

    def query():
        ts.query(device_id="DEV-3", fault_code="ERR04")

    results = sweep(query, LEVELS, TOTAL)
    rows = {c: results[c].to_dict() for c in LEVELS}

    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单9 Trace查询 并发-QPS 曲线", SHOT / "08_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS, {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                            "p95": [rows[c]["p95_ms"] for c in LEVELS]},
                   "工单9 Trace查询 并发-时延曲线", SHOT / "09_并发时延曲线.png",
                   xlabel="并发数", ylabel="ms")

    # 评测门禁耗时
    from eval_gate import EvalGate
    t0 = time.perf_counter()
    rep = EvalGate().run("golden", "full", limit=10)
    gate_ms = (time.perf_counter() - t0) * 1000
    viz.bar_chart(["评测+门禁耗时(s)"], [round(gate_ms / 1000, 2)],
                  "工单9 一键评测门禁耗时", SHOT / "10_门禁耗时.png",
                  ylabel="秒", color="#2E86DE", fmt="{:.2f}")

    report = {"levels": rows, "gate_ms": round(gate_ms, 1), "verdict": rep["gate"]["verdict"]}
    (Path(__file__).resolve().parent / "perf_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"qps_16": rows[16]["qps"], "p95_16_ms": rows[16]["p95_ms"],
                      "gate_s": round(gate_ms / 1000, 2), "verdict": report["verdict"]},
                     ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
