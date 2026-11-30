"""工单4（03-1）测试执行器：跑 unittest + 生成对比/图谱截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单4_多模态知识工程" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                          # noqa: E402
from knowledge_pipeline import KnowledgePipeline  # noqa: E402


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
                          "工单4 单元测试结果", SHOT / "01_单元测试通过情况.png")

    summary = KnowledgePipeline().run()

    # 三方案 Hit@3 对比
    h = summary["hit_at_3_comparison"]
    viz.multi_bar(["固定切块", "锚点切块", "Parent-Child"],
                  {"Hit@3": [h["fixed"]["hit_at_3"], h["anchor"]["hit_at_3"], h["parent_child"]["hit_at_3"]],
                   "MRR": [h["fixed"]["mrr"], h["anchor"]["mrr"], h["parent_child"]["mrr"]]},
                  "工单4 三方案切块 Hit@3 / MRR 对比", SHOT / "02_三方案Hit对比.png",
                  ylabel="比率")

    # 解析加速比
    ps = summary["parse"]
    viz.bar_chart(["串行(s)", "并发(s)", "加速比"],
                  [ps["serial_s"], ps["concurrent_s"], ps["speedup"]],
                  "工单4 异步并发解析 vs 串行", SHOT / "03_解析加速比.png",
                  ylabel="秒 / 倍", color="#5f27cd", fmt="{:.2f}")

    # 图谱节点分布
    labels = summary["graph"]["node_labels"]
    viz.bar_chart(list(labels.keys()), list(labels.values()),
                  "工单4 知识图谱实体分布", SHOT / "04_图谱实体分布.png",
                  ylabel="数量", color="#10AC84")

    # ERR04 五元组查询
    q = summary["graph_queries"]
    body = ("故障码 ERR04 图谱溯源：\n\n"
            f"根因: {q['ERR04_root_causes']}\n\n"
            f"维修措施: {q['ERR04_measures']}\n\n"
            f"所需备件: {q['ERR04_spares']}\n\n"
            f"图谱规模: 节点 {summary['graph']['nodes']} / 关系 {summary['graph']['edges']}\n"
            f"Cypher 语句: {summary['cypher_statements']} 条")
    viz.text_panel("工单4 ERR04 五元组图谱查询（控制台回放）", body,
                   SHOT / "05_ERR04图谱查询.png")

    out = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "parse": summary["parse"],
        "graph": summary["graph"],
        "chunk_counts": summary["chunk_counts"],
        "hit_at_3_comparison": h,
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ["tests_total", "tests_passed", "tests_failed"]},
                     ensure_ascii=False))
    return out


if __name__ == "__main__":
    main()
