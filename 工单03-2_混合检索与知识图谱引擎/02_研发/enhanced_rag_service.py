#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 任务5 —— 工业增强 RAG 统一检索服务。
职责：串联 黑话改写 → Dense/BM25 并发 → RRF → Reranker → GraphRAG，
      输出兼容工单02前端的统一 API 结构，并把检索明细写入 MongoDB 替身。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
=============================================================================
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from demo_data import KnowledgeBase
from graph_rag_engine import GraphRAGEngine
from hybrid_retriever import HybridRetriever
from mock_stores import MockRedis, MockReranker, RerankerConfig
from reranker_service import RerankerService
from slang_rewriter import SlangRewriter


@dataclass
class RetrievalTrace:
    """检索明细：供工单05 Trace 与 Badcase 关联分析。"""
    query: str
    standard_query: str
    dense_top20: list[str] = field(default_factory=list)
    bm25_top20: list[str] = field(default_factory=list)
    rrf_scores: list[dict[str, Any]] = field(default_factory=list)
    reranker_scores: list[dict[str, Any]] = field(default_factory=list)
    top3: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    token_cost: int = 0
    config_version: str = ""
    commit_sha: str = ""
    reranker_status: str = ""
    timestamp: str = ""

    def to_dict(self) -> dict[str, Any]:
        """转换为可入库 JSON。"""
        return self.__dict__.copy()


class MongoTraceStore:
    """MongoDB 检索明细存储替身：本地 JSONL，字段与生产集合一致。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def insert(self, trace: RetrievalTrace) -> None:
        """追加一条检索明细（生产环境替换为 pymongo.insert_one）。"""
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(trace.to_dict(), ensure_ascii=False) + "\n")


class EnhancedRAGService:
    """增强检索门面：所有检索能力的统一入口。"""

    def __init__(self, base_dir: str | Path,
                 commit_sha: str = "demo-9f3c1a2") -> None:
        self.base = Path(base_dir)
        self.commit_sha = commit_sha
        self.cache = MockRedis()
        self.kb = KnowledgeBase()
        self.rewriter = SlangRewriter(self.base / "slang_dict.json", self.cache)
        self.retriever = HybridRetriever(self.kb, self.cache)
        self.reranker = RerankerService(self.kb, MockReranker())
        self.graph = GraphRAGEngine(self.kb)
        self.trace_store = MongoTraceStore(self.base / "retrieval_trace.jsonl")

    # ------------------------------------------------------------------
    def set_reranker_fault(self, fail_mode: str, fail_times: int = 2) -> None:
        """注入 Reranker 故障，用于验证超时/重试/降级（演示开关）。"""
        self.reranker.reranker = MockReranker(
            RerankerConfig(fail_mode=fail_mode, fail_times=fail_times))

    # ------------------------------------------------------------------
    async def search_async(self, raw_query: str) -> dict[str, Any]:
        """增强检索主流程：改写→并发召回→RRF→Reranker→GraphRAG→写明细。"""
        t0 = time.perf_counter()
        rw = await self.rewriter.rewrite_one(raw_query)
        ret = await self.retriever.retrieve_async(rw.standard_query)
        rr = await self.reranker.rerank(rw.standard_query, ret["fused"], topk=3)
        gr = self.graph.enhance(rw.standard_query, rr.top3)
        top3 = gr["top3"]
        latency = (time.perf_counter() - t0) * 1000
        trace = RetrievalTrace(
            query=raw_query, standard_query=rw.standard_query,
            dense_top20=ret["dense_top20"], bm25_top20=ret["bm25_top20"],
            rrf_scores=ret["fused"][:10], reranker_scores=rr.top3,
            top3=[x["chunk_id"] for x in top3], latency_ms=round(latency, 2),
            # Token 成本 = 改写LLM(缓存命中为0) + Embedding/Reranker/图谱固定开销
            token_cost=rw.token_cost + 60,
            config_version=self.retriever.config_version,
            commit_sha=self.commit_sha, reranker_status=rr.reranker_status,
            timestamp=datetime.now().isoformat(timespec="seconds"))
        self.trace_store.insert(trace)
        return {"query_info": {"raw": raw_query, "standard": rw.standard_query,
                               "entities": rw.entities,
                               "candidates": rw.candidates,
                               "injections": rw.injections},
                "retrieval": {"dense_top20": ret["dense_top20"],
                              "bm25_top20": ret["bm25_top20"],
                              "reranker_status": rr.reranker_status,
                              "attempts": rr.attempts, "logs": rr.logs},
                "top3": top3, "graph": gr["graph"],
                "metrics": {"latency_ms": round(latency, 2),
                            "token_cost": trace.token_cost,
                            "cache_hit": rw.cache_hit or ret["cache_hit"],
                            "config_version": self.retriever.config_version,
                            "commit_sha": self.commit_sha}}

    def search(self, raw_query: str) -> dict[str, Any]:
        """同步检索入口。"""
        return asyncio.run(self.search_async(raw_query))

    # ------------------------------------------------------------------
    @staticmethod
    def to_frontend(response: dict[str, Any]) -> dict[str, Any]:
        """兼容工单02前端：把 top3 映射为 {id,title,content,source,score}。"""
        return {"answer_candidates": [
            {"id": x["chunk_id"], "title": x["title"],
             "content": x["content"], "source": x.get("doc", ""),
             "score": x.get("fused_score", 0)}
            for x in response["top3"]],
            "diagnosis_evidence": response["graph"]["evidence_paths"][:6],
            "reranker_status": response["retrieval"]["reranker_status"]}
