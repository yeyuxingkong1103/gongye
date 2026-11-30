"""工单5 性能压测：混合检索 QPS/时延 + 有/无缓存对比。"""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单5_混合检索与图谱增强" / "研发" / "src"
SHOT = ROOT / "工单5_混合检索与图谱增强" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                       # noqa: E402
from farmind.perf import sweep                # noqa: E402
from hybrid_retriever import HybridRetriever  # noqa: E402

QUERY = "主起升汇川变频器跳红灯报ERR04，设备启动不了怎么办"
LEVELS = [1, 4, 8, 16]
TOTAL = 60


def main() -> dict:
    r = HybridRetriever().build()

    def one():
        r.retrieve_sync(QUERY, top_k=3, use_cache=False)

    results = sweep(one, LEVELS, total=TOTAL)
    rows = {c: results[c].to_dict() for c in LEVELS}

    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单5 混合检索 并发-QPS 曲线", SHOT / "07_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS,
                   {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                    "p95": [rows[c]["p95_ms"] for c in LEVELS]},
                   "工单5 混合检索 并发-时延曲线", SHOT / "08_并发时延曲线.png",
                   xlabel="并发数", ylabel="ms")

    # 有/无缓存时延对比
    import time
    def timed(use_cache: bool, n: int = 40) -> float:
        r2 = HybridRetriever().build()
        if use_cache:
            r2.retrieve_sync(QUERY, use_cache=True)  # 预热
        t0 = time.perf_counter()
        for _ in range(n):
            r2.retrieve_sync(QUERY, use_cache=use_cache)
        return (time.perf_counter() - t0) / n * 1000

    cold = timed(False)
    warm = timed(True)
    viz.bar_chart(["无缓存", "有缓存"], [cold, warm],
                  "工单5 有/无缓存平均时延(ms)", SHOT / "09_缓存时延对比.png",
                  ylabel="ms", color="#10AC84")

    report = {"levels": rows,
              "cache_latency_ms": {"no_cache": round(cold, 2), "with_cache": round(warm, 2)},
              "speedup_cache": round(cold / warm, 2) if warm else 0}
    out = Path(__file__).resolve().parent
    (out / "perf_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
