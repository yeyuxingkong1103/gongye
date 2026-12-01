"""回填 MRR@3 / Recall@3 到检索评测报告（工单03-2 项6）。

run9 的 eval_retrieval 汇总 summary 时未抄入 mrr/recall@3 字段、也未落 per_query 文件。
本脚本利用 run9 写热的语义缓存（hybrid 117 条全命中）快速重算，把 mrr/recall@3/per_query_file
注入 data/kb/eval_reports/retrieval_summary.json，并生成 per_query_<tag>.jsonl 逐条明细。

不重新加载 reranker 计算（缓存命中直接返回），仅用于补全指标，不改写 hit@3 结果。
用法：
    set PYTHONPATH=src && set MOCK_LLM=true && python scripts/backfill_mrr.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from industrial_diag.config import settings  # noqa: E402
from industrial_diag.eval.golden import load_golden  # noqa: E402
from industrial_diag.eval.rag_eval import evaluate  # noqa: E402
from industrial_diag.retrieval.hybrid import HybridRetriever  # noqa: E402


def main() -> None:
    golden = load_golden()
    summary_path = settings.kb_dir / "eval_reports" / "retrieval_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    reports = summary.setdefault("config_reports", {})

    for cfg in ["hybrid", "baseline"]:
        doc_level = (cfg == "baseline")
        r = HybridRetriever(cfg)
        # write_badcase=False：不覆盖 run9 已生成的 badcases；per_query 仍会写出
        rep = evaluate(r, golden, top_k=3, tag=cfg, doc_level=doc_level, write_badcase=False)
        entry = reports.get(cfg, {})
        entry["mrr"] = rep.get("mrr")
        entry["recall@3"] = rep.get("recall@3")
        entry["per_query_file"] = rep.get("per_query_file")
        reports[cfg] = entry
        print(f"{cfg}: hit@3={rep.get('hit@3_rate')} mrr={rep.get('mrr')} "
              f"recall@3={rep.get('recall@3')} cache_hits={rep.get('cache_hits')} "
              f"per_query={rep.get('per_query_file')}")

    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n已回填 mrr/recall@3 → {summary_path}")


if __name__ == "__main__":
    main()
