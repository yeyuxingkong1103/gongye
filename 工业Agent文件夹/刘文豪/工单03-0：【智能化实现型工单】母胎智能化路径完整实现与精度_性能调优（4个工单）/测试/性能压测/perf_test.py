"""工单3 性能压测：端到端 15 动作综合集成 QPS/时延。"""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单3_智能化总体集成" / "研发" / "src"
SHOT = ROOT / "工单3_智能化总体集成" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                        # noqa: E402
from farmind.perf import sweep                 # noqa: E402
from integration_pipeline import IntegrationPipeline  # noqa: E402

LEVELS = [1, 4, 8]
TOTAL = 12


def main() -> dict:
    pipe = IntegrationPipeline()

    def one():
        pipe.run()

    results = sweep(one, LEVELS, TOTAL)
    rows = {c: results[c].to_dict() for c in LEVELS}
    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单3 E2E 并发-QPS 曲线", SHOT / "06_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS, {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                            "p95": [rows[c]["p95_ms"] for c in LEVELS]},
                   "工单3 E2E 并发-时延曲线", SHOT / "07_并发时延曲线.png",
                   xlabel="并发数", ylabel="ms")
    report = {"levels": rows}
    (Path(__file__).resolve().parent / "perf_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({c: {"qps": rows[c]["qps"], "p95_ms": rows[c]["p95_ms"]} for c in LEVELS},
                     ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
