#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""评测入口：运行金测集与 Badcase 复测，生成本机真实评测报告。"""
from __future__ import annotations

import json
from pathlib import Path

from enhanced_rag_service import EnhancedRAGService
from rag_evaluator import RAGEvaluator

BASE = Path(__file__).resolve().parent


class EvalRunner:
    """评测执行器类：封装"构建服务→执行评测→落盘报告→打印摘要"完整流程。

    对应工单03-2 任务5 的自动化评测入口要求。用 class 封装便于注入不同的
    数据路径与依赖服务，也满足"面向对象编程"的工程规范。
    """

    def __init__(self, base_dir: Path = BASE) -> None:
        """初始化评测执行器。

        参数：
            base_dir: 数据与报告所在目录。
        """
        self.base_dir = base_dir
        self.service = EnhancedRAGService(base_dir)
        self.evaluator = RAGEvaluator(
            self.service,
            base_dir / "golden_test_set.jsonl",
            base_dir / "badcases.jsonl",
            base_dir / "eval_report.json",
        )

    def run(self) -> dict:
        """执行评测并落盘，返回精简摘要 dict。"""
        report = self.evaluator.run()
        report["badcase_recheck"] = self.evaluator.recheck_badcases()
        self.evaluator.save_report(report)
        return {
            "hard_gate": report["hard_gate"],
            "cold_metrics": {k: report["cold"][k] for k in
                             ("total", "hit_at_3", "recall_at_3", "mrr")},
            "warm_metrics": {k: report["warm"][k] for k in
                             ("total", "hit_at_3", "recall_at_3", "mrr")},
            "latency": report["latency"],
            "badcase_fixed": sum(1 for b in report["badcase_recheck"] if b["fixed"]),
            "badcase_total": len(report["badcase_recheck"]),
        }


def main() -> None:
    """兼容入口：调用 EvalRunner 执行评测并打印摘要。"""
    summary = EvalRunner().run()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
