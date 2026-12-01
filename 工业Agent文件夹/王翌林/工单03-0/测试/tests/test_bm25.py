# -*- coding: utf-8 -*-
from indus_agent.retrieval.bm25 import BM25Index


def _chunks():
    return [
        {"chunk_id": "c1", "doc_id": "d1", "section": "案例21", "category": "故障库",
         "fault_codes": ["ERR04"], "components": ["IGBT"], "spares": [],
         "text": "变频器加速运行过流 ERR04 IGBT模块异常"},
        {"chunk_id": "c2", "doc_id": "d1", "section": "案例22", "category": "故障库",
         "fault_codes": ["ERR02"], "components": ["母线"], "spares": [],
         "text": "减速时直流母线过压 ERR02 制动电阻"},
    ]


def test_code_exact_match_ranked_first():
    idx = BM25Index().build(_chunks())
    hits = idx.search("ERR04", top_k=2)
    assert hits and hits[0].chunk_id == "c1"


def test_no_match_returns_empty():
    idx = BM25Index().build(_chunks())
    assert idx.search("完全不存在的词汇xyz", top_k=2) == []
