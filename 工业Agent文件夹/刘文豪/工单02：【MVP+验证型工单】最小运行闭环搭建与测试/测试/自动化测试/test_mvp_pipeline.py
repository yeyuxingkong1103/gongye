"""工单02 单元测试（Python 标准库 unittest / pyunit）。

覆盖：索引构建、Top-K 检索、ERR04 场景召回、端到端问答、Badcase 抓包、
评测指标与缺陷归类。全部离线可跑，无需真实模型。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单2_MVP最小闭环" / "研发" / "src"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind.golden import Evaluator, GoldenBuilder   # noqa: E402
from farmind.models import Chunk                      # noqa: E402
from badcase_pool import BadcasePool                  # noqa: E402
from mvp_pipeline import MvpRagPipeline               # noqa: E402


class TestMvpPipeline(unittest.TestCase):
    """MVP 流水线核心行为测试。"""

    @classmethod
    def setUpClass(cls) -> None:
        # 建库较重，整个测试类只建一次
        cls.pipe = MvpRagPipeline()
        cls.pipe.build_index()

    def test_index_built(self) -> None:
        """索引应成功构建且 Chunk 数 > 100。"""
        self.assertGreater(self.pipe.chunk_count, 100)
        self.assertEqual(self.pipe.chunk_count, len(self.pipe.store))

    def test_retrieve_top_k(self) -> None:
        """检索应返回不超过 K 条结果且分数降序。"""
        hits = self.pipe.retrieve("电机轴承温度过高", top_k=3)
        self.assertLessEqual(len(hits), 3)
        scores = [s for _, s in hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_err04_recalled(self) -> None:
        """ERR04 场景应在 Top-3 召回到含该代码/补充案例的内容（代码不被完全漂移）。"""
        hits = self.pipe.retrieve("主起升汇川变频器跳红灯报 ERR04 怎么修？", top_k=3)
        texts = " ".join(c.content for c, _ in hits)
        sources = [c.source for c, _ in hits]
        self.assertTrue("ERR04" in texts or any("ERR04" in s for s in sources))

    def test_answer_structure(self) -> None:
        """端到端问答应返回非空回复、3 张卡片与 Token 统计。"""
        res = self.pipe.answer("汇川变频器报 ERR04 怎么办？")
        self.assertTrue(res.answer.strip())
        self.assertEqual(len(res.chunks), 3)
        self.assertGreater(res.total_tokens, 0)
        self.assertGreaterEqual(res.latency_ms, 0.0)

    def test_empty_query_safe(self) -> None:
        """空查询不应抛异常。"""
        res = self.pipe.answer("")
        self.assertIsInstance(res.answer, str)

    def test_badcase_pool_roundtrip(self) -> None:
        """Badcase 写入后可正确读回并统计。"""
        with tempfile.TemporaryDirectory() as tmp:
            pool = BadcasePool(Path(tmp) / "bc.jsonl")
            pool.append("q1", [{"source": "a"}], "ans", "CODE_DRIFT")
            pool.append("q2", [{"source": "b"}], "ans", "CHUNK_BROKEN")
            recs = pool.load_all()
            self.assertEqual(len(recs), 2)
            self.assertEqual(pool.stats()["CODE_DRIFT"], 1)

    def test_badcase_rejects_bad_type(self) -> None:
        """非法缺陷类型应被拒绝。"""
        with tempfile.TemporaryDirectory() as tmp:
            pool = BadcasePool(Path(tmp) / "bc.jsonl")
            with self.assertRaises(ValueError):
                pool.append("q", [], "a", "UNKNOWN")

    def test_defect_classification_code_drift(self) -> None:
        """查询含 ERR04 但召回 ERR02 内容，应判为 CODE_DRIFT。"""
        chunk = Chunk("c1", "d1", "故障库/50个故障案例库.md", "案例", "变频器报 ERR02 欠压")
        sample = {"query": "ERR04 怎么修", "expected_doc": "故障库/补充案例_起升变频器ERR04过流.md",
                  "key_entities": ["ERR04"]}
        self.assertEqual(Evaluator.classify([chunk], sample), "CODE_DRIFT")

    def test_evaluator_metrics_range(self) -> None:
        """在 15 条样本上评测，指标应落在 [0,1]。"""
        samples = GoldenBuilder().build_all()[:15]
        ev = Evaluator(top_k=3)
        report = ev.evaluate(samples, lambda q, k: [c for c, _ in self.pipe.retrieve(q, k)])
        self.assertGreaterEqual(report["hit_at_3"], 0.0)
        self.assertLessEqual(report["hit_at_3"], 1.0)
        self.assertEqual(len(report["details"]), 15)

    def test_cost_report_fields(self) -> None:
        """成本报表应包含 Embedding 与 LLM 两部分。"""
        self.pipe.answer("轴承温度过高")
        cost = self.pipe.cost_report()
        self.assertIn("embedding", cost)
        self.assertIn("llm", cost)


if __name__ == "__main__":
    unittest.main(verbosity=2)
