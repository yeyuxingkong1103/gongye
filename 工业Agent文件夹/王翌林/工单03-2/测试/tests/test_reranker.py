# -*- coding: utf-8 -*-
"""任务3：Reranker 正常/超时/异常降级与短码保护。"""
from __future__ import annotations

import time

from wo032.retrieval.reranker import LexicalReranker, RerankService


def _hits():
    return [
        {"chunk_id": "c1", "text": "电机轴承温度过高，检查润滑", "section": "案例 04"},
        {"chunk_id": "c2", "text": "变频器 ERR04 过流，检查 IGBT 模块", "section": "ERR04 专题"},
        {"chunk_id": "c3", "text": "PLC 掉站排查", "section": "案例 21"},
    ]


def test_lexical_rerank_ok():
    service = RerankService(backend="lexical", timeout_s=3, retry=2, top_n=3)
    result = service.rerank("变频器 ERR04 过流怎么处理", _hits(), ["ERR04"])
    assert result["status"] == "ok"
    assert result["hits"][0]["chunk_id"] == "c2"
    assert "rerank_score" in result["hits"][0]


def test_timeout_falls_back_to_rrf_order():
    class SlowEngine(LexicalReranker):
        def score(self, query, text):
            time.sleep(0.5)
            return 0.1

    service = RerankService(backend="lexical", timeout_s=0.05, retry=1, top_n=3)
    service.engine = SlowEngine()
    result = service.rerank("ERR04", _hits(), ["ERR04"])
    assert result["status"] == "fallback"
    assert result["attempts"] == 2
    assert [h["chunk_id"] for h in result["hits"]] == ["c1", "c2", "c3"]


def test_exception_falls_back():
    class BrokenEngine(LexicalReranker):
        def score(self, query, text):
            raise RuntimeError("model server 503")

    service = RerankService(backend="lexical", timeout_s=3, retry=2, top_n=3)
    service.engine = BrokenEngine()
    result = service.rerank("ERR04", _hits(), [])
    assert result["status"] == "fallback"
    assert "503" in result["error"]


def test_code_protection_keeps_fault_chunk():
    class ReverseEngine(LexicalReranker):
        def score(self, query, text):
            return 1.0 if "PLC" in text else 0.1

    service = RerankService(backend="lexical", timeout_s=3, retry=0, top_n=3)
    service.engine = ReverseEngine()
    hits = _hits() + [{"chunk_id": "c4", "text": "保养计划", "section": "年度保养"}]
    result = service.rerank("ERR04 过流", hits, ["ERR04"])
    ids = [h["chunk_id"] for h in result["hits"]]
    assert "c2" in ids  # 含目标故障码的切片被保护进入 Top-3
    assert len(ids) == 3
