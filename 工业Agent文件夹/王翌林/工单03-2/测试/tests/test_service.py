# -*- coding: utf-8 -*-
"""任务5：增强 RAG 服务编排、缓存与成本核算。"""
from __future__ import annotations

import asyncio
import re


def test_answer_structure(service):
    result = asyncio.run(service.answer("主起升变频器 ERR04 过流怎么处理"))
    for key in ("trace_id", "hits", "answer", "rewrite", "timings", "tokens",
                "cost", "config_version", "commit_sha", "reranker_status"):
        assert key in result
    assert len(result["hits"]) <= 3
    assert result["rewrite"]["entities"]["fault_codes"] == ["ERR04"]
    answer_text = result["answer"]["text"] if isinstance(result["answer"], dict) else result["answer"]
    assert "ERR04" in answer_text or "过流" in answer_text


def test_answer_cache_second_call(service):
    query = "电机启动就跳闸"
    asyncio.run(service.answer(query, use_cache=True))
    second = asyncio.run(service.answer(query, use_cache=True))
    assert second["from_cache"] is True
    assert sum(second["tokens"].values()) == 0
    assert service.cache.stats()["hits"] >= 1


def test_missing_fields_are_not_fabricated(service):
    result = asyncio.run(service.answer("今天天气怎么样"))
    assert result["hits"] is not None
    for hit in result["hits"]:
        assert hit.get("source")


def test_cost_breakdown(service):
    cost = service.estimate_cost({"rewrite": 100, "embedding": 50, "rerank": 200})
    assert cost["total_tokens"] == 350
    assert cost["cny"] > 0
    assert set(cost["breakdown"]) == {"rewrite", "embedding", "rerank"}


def test_trace_persisted(service):
    result = asyncio.run(service.answer("PLC 掉站 BF 红灯"))
    trace = service.get_trace(result["trace_id"])
    assert trace is not None
    assert trace["config_version"] == service.cfg["config_version"]
    assert re.match(r"TR-", result["trace_id"])
