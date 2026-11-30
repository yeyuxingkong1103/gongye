"""工单02 测试执行器：跑 unittest → 生成结果 JSON 与过程截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT_DIR = Path(__file__).resolve().parent / "截图"
SHOT_DIR.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单2_MVP最小闭环" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                                   # noqa: E402
from farmind.golden import Evaluator, GoldenBuilder      # noqa: E402
from mvp_pipeline import MvpRagPipeline                  # noqa: E402


class Recorder(unittest.TextTestResult):
    """记录每个用例的通过/失败状态。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.records.append((test.shortDescription() or test.id().split(".")[-1], True))

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.records.append((test.shortDescription() or test.id().split(".")[-1], False))

    def addError(self, test, err):
        super().addError(test, err)
        self.records.append((test.shortDescription() or test.id().split(".")[-1], False))


def main() -> dict:
    loader = unittest.TestLoader()
    suite = loader.discover(str(TEST_DIR), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2, resultclass=Recorder)
    result = runner.run(suite)
    names = [n for n, _ in result.records]
    statuses = [ok for _, ok in result.records]

    # 截图1：单元测试通过情况
    viz.test_report_image(names, statuses, "工单02 单元测试结果",
                          SHOT_DIR / "01_单元测试通过情况.png")

    # 截图2：MVP 检索基线指标
    pipe = MvpRagPipeline()
    pipe.build_index()
    samples = GoldenBuilder().build_all()
    report = Evaluator(3).evaluate(samples, lambda q, k: [c for c, _ in pipe.retrieve(q, k)])
    viz.bar_chart(["Hit@3", "Recall@3", "MRR"],
                  [report["hit_at_3"], report["recall_at_3"], report["mrr"]],
                  "工单02 MVP 纯向量检索基线指标", SHOT_DIR / "02_MVP基线指标.png",
                  ylabel="比率", color="#EE5A24")

    # 截图3：一次真实问答运行效果
    res = pipe.answer("主起升汇川变频器跳红灯报 ERR04，设备启动不了怎么办？")
    body = res.answer + "\n\n--- Top-3 召回 ---\n"
    for i, c in enumerate(res.chunks, 1):
        body += f"#{i} [{c.score:.4f}] {c.source} | {c.section} | {c.char_len}字\n"
    body += f"\n耗时: {res.latency_ms:.1f}ms  Token: {res.total_tokens}"
    viz.text_panel("工单02 MVP 问答运行效果（控制台回放）", body,
                   SHOT_DIR / "03_问答运行效果.png")

    summary = {
        "tests_total": len(statuses),
        "tests_passed": sum(statuses),
        "tests_failed": len(statuses) - sum(statuses),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "mvp_baseline": {
            "hit_at_3": report["hit_at_3"], "recall_at_3": report["recall_at_3"],
            "mrr": report["mrr"], "defect_distribution": report["defect_distribution"],
            "sample_count": report["total"], "chunk_count": pipe.chunk_count,
        },
    }
    out = Path(__file__).resolve().parent / "test_results.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    main()
