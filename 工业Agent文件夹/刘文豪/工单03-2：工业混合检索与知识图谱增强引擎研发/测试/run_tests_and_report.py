"""工单5（03-2）测试执行器：跑 unittest + 生成对比/成本截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单5_混合检索与图谱增强" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                          # noqa: E402
from eval_hybrid import HybridEvaluator          # noqa: E402


class Recorder(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.records = []

    def addSuccess(self, t):
        super().addSuccess(t)
        self.records.append((t.shortDescription() or t.id().split(".")[-1], True))

    def addFailure(self, t, e):
        super().addFailure(t, e)
        self.records.append((t.shortDescription() or t.id().split(".")[-1], False))

    def addError(self, t, e):
        super().addError(t, e)
        self.records.append((t.shortDescription() or t.id().split(".")[-1], False))


def main() -> dict:
    suite = unittest.TestLoader().discover(str(TEST_DIR), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2, resultclass=Recorder).run(suite)
    viz.test_report_image([n for n, _ in result.records], [ok for _, ok in result.records],
                          "工单5 单元测试结果", SHOT / "01_单元测试通过情况.png")

    ev = HybridEvaluator()
    summary = ev.run()
    b, h = summary["baseline"], summary["hybrid"]

    viz.multi_bar(["Hit@3", "Recall@3", "MRR"],
                  {"Dense基线": [b["hit_at_3"], b["recall_at_3"], b["mrr"]],
                   "混合检索": [h["hit_at_3"], h["recall_at_3"], h["mrr"]]},
                  "工单5 基线 vs 混合检索（同一 Golden Set）",
                  SHOT / "02_基线vs混合检索.png", ylabel="比率")

    bc = summary["badcase"]
    viz.bar_chart(["Badcase 总数", "修复成功", "修复率(%)"],
                  [bc["total"], bc["fixed"], bc["fix_rate"] * 100],
                  "工单5 Badcase 修复前后对照", SHOT / "03_Badcase修复率.png",
                  ylabel="数量/百分比", color="#EE5A24", fmt="{:.0f}")

    nc, wc = summary["cache"]["no_cache"], summary["cache"]["with_cache"]
    viz.multi_bar(["平均时延(ms)", "缓存命中率(%)"],
                  {"无缓存": [nc["avg_latency_ms"], nc["cache_stats"]["hit_rate"] * 100],
                   "有缓存": [wc["avg_latency_ms"], wc["cache_stats"]["hit_rate"] * 100]},
                  "工单5 有/无缓存成本对比", SHOT / "04_缓存成本对比.png")

    lat = summary["retriever_cost"]["latency"]
    viz.bar_chart(["p50(ms)", "p95(ms)"], [lat.get("p50_ms", 0), lat.get("p95_ms", 0)],
                  "工单5 检索时延 p50/p95", SHOT / "05_检索时延.png",
                  ylabel="ms", color="#5f27cd")

    # ERR04 检索运行效果
    res = ev.hybrid.retrieve_sync("主起升汇川变频器跳红灯报04怎么修", use_cache=False)
    body = (f"原始: {res.query}\n标准化: {res.standardized}\n代码: {res.codes}\n"
            f"reranker: {res.reranker_status}\n图谱证据: {res.graph_evidence}\n\nTop-3:\n")
    for i, hit in enumerate(res.final, 1):
        body += (f"#{i} [dense {hit.dense_score:.3f} | bm25 {hit.bm25_score:.1f} | "
                 f"rrf {hit.rrf_score:.4f} | rerank {hit.rerank_score:.3f}] "
                 f"{hit.chunk.source} | {hit.chunk.section}\n")
    viz.text_panel("工单5 ERR04 混合检索运行效果", body, SHOT / "06_ERR04检索效果.png")

    out = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "baseline": b, "hybrid": h, "improvement_pt": summary["improvement_pt"],
        "badcase": bc, "cache": summary["cache"],
        "retriever_cost": summary["retriever_cost"],
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ["tests_total", "tests_passed", "tests_failed",
                                          "improvement_pt"]}, ensure_ascii=False))
    return out


if __name__ == "__main__":
    main()
