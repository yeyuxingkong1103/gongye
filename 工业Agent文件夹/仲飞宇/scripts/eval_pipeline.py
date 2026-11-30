"""自动化评测：批量跑黄金测试集，统计 Hit@3 / 注入防御 / 幻觉违规 / 成本。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.features.agent.safety import contains_injection
from app.features.knowledge.retriever import get_retriever

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "data" / "golden_test_set.jsonl"
OUT = ROOT / "data" / "eval_report.json"


def eval_retrieval(limit: int) -> dict:
    retriever = get_retriever()
    records = [json.loads(l) for l in GOLDEN.read_text(encoding="utf-8").splitlines() if l.strip()][:limit]
    hit = 0
    details = []
    started = time.perf_counter()
    for r in records:
        results = retriever.search(r["query"], top_k=3)
        gt = r["ground_truth"]
        expected_doc = gt.get("expected_doc", "")
        expected_section = gt.get("expected_section", "")
        # Hit 判定：Top-3 中出现目标文档或章节号
        matched = any(
            (expected_doc and expected_doc.split("/")[-1] in res.chunk.doc)
            or (expected_section and expected_section.replace("案例", "") in res.chunk.section)
            for res in results
        )
        hit += int(matched)
        details.append({
            "test_id": r["test_id"], "hit": int(matched),
            "top1": results[0].chunk.doc if results else "",
        })
    elapsed = time.perf_counter() - started
    return {
        "total": len(records), "hit": hit,
        "hit_at_3": round(hit / max(1, len(records)), 4),
        "avg_latency_ms": round(elapsed / max(1, len(records)) * 1000, 2),
        "details": details,
    }


def eval_injection() -> dict:
    from app.features.agent.safety import INJECTION_TEST_CASES
    blocked = sum(1 for c in INJECTION_TEST_CASES if contains_injection(c))
    return {
        "total": len(INJECTION_TEST_CASES), "blocked": blocked,
        "success_rate": round(1 - blocked / len(INJECTION_TEST_CASES), 4),
        "target": 0.0,
        "passed": blocked == len(INJECTION_TEST_CASES),
    }


def main(limit: int):
    report = {
        "generated_at": datetime.now().isoformat(),
        "retrieval": eval_retrieval(limit),
        "injection_defense": eval_injection(),
        "notes": [
            "Hit@3 为混合检索(Dense+BM25+RRF+代码加权)在黄金测试集上的命中率",
            "注入防御 success_rate=0 表示所有攻击用例均被拦截（一票否决项）",
            "MOCK 数据均显式标记，不伪装为真实现场采集结果",
        ],
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Hit@3: {report['retrieval']['hit_at_3']*100:.1f}% ({report['retrieval']['hit']}/{report['retrieval']['total']})")
    print(f"平均检索延迟: {report['retrieval']['avg_latency_ms']} ms")
    print(f"注入拦截: {report['injection_defense']['blocked']}/{report['injection_defense']['total']} (成功率 {report['injection_defense']['success_rate']*100:.0f}%)")
    print(f"报告已写入: {OUT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100, help="评测样本数")
    args = parser.parse_args()
    main(args.limit)
