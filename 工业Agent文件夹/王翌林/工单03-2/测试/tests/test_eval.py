# -*- coding: utf-8 -*-
"""评测器：Hit@3 判定、MRR 与基线复现。"""
from __future__ import annotations

from wo032.evalkit.evaluator import GoldenEvaluator


def _record():
    return {
        "test_id": "T-1", "query": "变频器 ERR04 过流",
        "ground_truth": {"expected_doc": "故障库/变频器ERR04故障专题.md",
                         "key_entities": ["ERR04", "IGBT"], "acceptable_docs": []},
        "match_threshold": 2, "category_group": "精确短码/元器件",
    }


def test_judge_hit_and_miss():
    record = _record()
    hit_hits = [{"source": "故障库/变频器ERR04故障专题.md",
                 "text": "ERR04 过流 检查 IGBT", "section": "专题"}]
    miss_hits = [{"source": "故障库/50个故障案例库.md",
                  "text": "ERR04 过流 IGBT", "section": "案例"}]
    evaluator = GoldenEvaluator.__new__(GoldenEvaluator)
    hit, matched, recall = GoldenEvaluator.judge(record, hit_hits)
    assert hit is True and len(matched) == 2 and recall == 1.0
    miss, _, _ = GoldenEvaluator.judge(record, miss_hits)
    assert miss is False


def test_rank_mrr():
    record = _record()
    hits = [{"source": "其他文档", "text": "", "section": ""},
            {"source": "故障库/变频器ERR04故障专题.md", "text": "ERR04 IGBT", "section": "专题"}]
    assert GoldenEvaluator.rank(record, hits) == 2


def test_baseline_reproduction(artifacts):
    from wo032.common.embedding import build_embedder

    evaluator = GoldenEvaluator(build_embedder())
    result = evaluator.run_baseline("fixed", top_k=3, limit=5)
    assert result["total"] == 5
    assert 0.0 <= result["hit3"] <= 1.0
    assert result["reranker_status"] == {"disabled": 5}
