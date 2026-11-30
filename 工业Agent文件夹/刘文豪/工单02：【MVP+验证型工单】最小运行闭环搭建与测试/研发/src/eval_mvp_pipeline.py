"""工单02 —— 批量自动化评测脚本。

遍历 100+ 条黄金测试集，跑 MVP 纯向量检索，统计 Hit@3 并归类 Badcase，
输出逐条明细（eval_mvp_results.jsonl）与汇总（eval_mvp_summary.json）。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from farmind.golden import Evaluator, GoldenBuilder   # noqa: E402
from mvp_pipeline import MvpRagPipeline               # noqa: E402


class MvpEvaluator:
    """MVP 评测器：Hit@3 + Badcase 归类 + 成本统计。"""

    def __init__(self, pipeline: Optional[MvpRagPipeline] = None) -> None:
        self.pipeline = pipeline or MvpRagPipeline()
        self.out_dir = ROOT / "outputs" / "工单02"
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def build_dataset(self) -> List[dict]:
        """构建（或复用）黄金测试集。"""
        path = self.out_dir / "golden_test_set.jsonl"
        if not path.exists():
            GoldenBuilder().write(path)
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

    def run(self) -> Dict:
        """执行批量评测，返回汇总结果。"""
        samples = self.build_dataset()
        evaluator = Evaluator(top_k=3)
        t0 = time.perf_counter()
        report = evaluator.evaluate(
            samples,
            lambda q, k: [c for c, _ in self.pipeline.retrieve(q, k)],
        )
        elapsed = (time.perf_counter() - t0) * 1000

        # 逐条明细落盘
        detail_path = self.out_dir / "eval_mvp_results.jsonl"
        with detail_path.open("w", encoding="utf-8") as f:
            for d in report["details"]:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")

        summary = {
            "工单": "工单02", "方案": "FixedChunk + Dense-only",
            "chunk_size": self.pipeline.settings.fixed_chunk_size,
            "chunk_overlap": self.pipeline.settings.fixed_chunk_overlap,
            "chunk_count": self.pipeline.chunk_count,
            "sample_count": report["total"],
            "hit_at_3": report["hit_at_3"],
            "recall_at_3": report["recall_at_3"],
            "mrr": report["mrr"],
            "defect_distribution": report["defect_distribution"],
            "eval_elapsed_ms": round(elapsed, 1),
            "avg_latency_ms": round(elapsed / max(1, report["total"]), 2),
            "cost": self.pipeline.cost_report(),
        }
        (self.out_dir / "eval_mvp_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary


if __name__ == "__main__":
    result = MvpEvaluator().run()
    print(json.dumps(result, ensure_ascii=False, indent=2))
