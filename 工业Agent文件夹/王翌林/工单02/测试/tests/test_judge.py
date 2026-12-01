# -*- coding: utf-8 -*-
"""评测裁判单元测试：命中判定与三大缺陷归因。"""
from mvp_rag.judge import Judge
from mvp_rag.vector_store import SearchHit


def _hit(doc_id: str, text: str, score: float = 0.8, section: str = "") -> SearchHit:
    return SearchHit(chunk_id="c1", doc_id=doc_id, section=section, text=text, score=score, length=len(text))


def test_match_true_when_entities_reached():
    record = {
        "query": "电机启动就跳闸",
        "match_threshold": 2,
        "ground_truth": {
            "expected_doc": "故障库/50个故障案例库.md",
            "key_entities": ["接线盒", "进水受潮", "绕组"],
        },
    }
    hits = [_hit("故障库/50个故障案例库.md", "接线盒密封失效进水受潮，导致绕组相间短路。")]
    hit, matched, _ = Judge().match(record, hits)
    assert hit is True
    assert "接线盒" in matched


def test_match_false_when_wrong_doc_or_few_entities():
    record = {
        "match_threshold": 2,
        "ground_truth": {"expected_doc": "点检标准/周点检表.md", "key_entities": ["接地电阻", "≤4Ω"]},
    }
    hits = [_hit("故障库/50个故障案例库.md", "接地电阻相关内容")]
    hit, _, _ = Judge().match(record, hits)
    assert hit is False


def test_classify_code_drift():
    record = {
        "query": "汇川变频器报 ERR04 怎么修？",
        "match_threshold": 1,
        "ground_truth": {"expected_doc": "故障库/50个故障案例库.md", "key_entities": ["ERR04"]},
    }
    hits = [_hit("故障库/50个故障案例库.md", "变频器报 ERR02 欠压故障，检查进线供电电源电压。")]
    defect, _ = Judge().classify(record, hits, False, [], "未命中")
    assert defect == "CODE_DRIFT"


def test_classify_chunk_broken():
    record = {
        "query": "周点检表里接地电阻标准是多少？",
        "match_threshold": 1,
        "ground_truth": {"expected_doc": "点检标准/周点检表.md", "key_entities": ["接地电阻", "≤4Ω"]},
    }
    hits = [_hit("点检标准/周点检表.md", "| 序号 | 点检项目 | 标准值 |\n| 1 | 接地电阻测量 |")]
    defect, _ = Judge().classify(record, hits, False, ["接地电阻"], "缺少标准值")
    assert defect == "CHUNK_BROKEN"


def test_hit_skips_classification():
    record = {"ground_truth": {"expected_doc": "x", "key_entities": []}}
    defect, _ = Judge().classify(record, [], True, [], "")
    assert defect == ""
