"""工单8 性能压测：网关对话并发 QPS/时延（Mock 推理，真实 vLLM 需 GPU 回填）。"""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单8_私有化部署与推理加速" / "研发" / "src"
SHOT = ROOT / "工单8_私有化部署与推理加速" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                        # noqa: E402
from farmind.perf import sweep                 # noqa: E402
from gateway import GatewayService             # noqa: E402

QUERY = "主起升汇川变频器跳红灯报04，设备启动不了怎么办"
LEVELS = [1, 4, 8, 16, 32]
TOTAL = 100


def main() -> dict:
    svc = GatewayService()

    def one():
        svc.handle_chat(QUERY, 0.9)

    results = sweep(one, LEVELS, total=TOTAL)
    rows = {c: results[c].to_dict() for c in LEVELS}
    base_qps = rows[1]["qps"]
    best_qps = max(rows[c]["qps"] for c in LEVELS)

    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单8 网关 并发-QPS 曲线", SHOT / "07_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS, {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                            "p95": [rows[c]["p95_ms"] for c in LEVELS]},
                   "工单8 网关 并发-时延曲线", SHOT / "08_并发时延曲线.png",
                   xlabel="并发数", ylabel="ms")
    viz.bar_chart(["单并发QPS", "峰值QPS", "提升倍数"],
                  [base_qps, best_qps, round(best_qps / base_qps, 2) if base_qps else 0],
                  "工单8 并发吞吐提升（Mock）", SHOT / "09_并发提升.png",
                  ylabel="QPS / 倍", color="#5f27cd", fmt="{:.2f}")

    report = {"levels": rows, "base_qps": base_qps, "best_qps": best_qps,
              "improvement_x": round(best_qps / base_qps, 2) if base_qps else 0,
              "note": "Mock 推理下测量；真实 vLLM 性能需 GPU 运行 install.sh + vllm 后回填。"}
    (Path(__file__).resolve().parent / "perf_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ["base_qps", "best_qps", "improvement_x"]},
                     ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
