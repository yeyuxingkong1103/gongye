# -*- coding: utf-8 -*-
"""03-2 工业增强 RAG 适配器（Dense+BM25→RRF→Reranker→图谱增强）。

默认直接调用同级 ``工单03-2/研发/src/wo032``（复用切片、bge 向量、图谱与缓存），
资源位置由03-2的common/config.py集中解析，不从03-3推测其资产目录。
避免重复建库；若目录不存在，则降级为本地字符二元组检索 + 图谱快照查询，保证
03-3 可独立运行。两种后端都会在结果中标记 ``rag_backend``。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

import networkx as nx

from ..common.config import CONFIG
from ..common.utils import json_read, jsonl_read

STOP = set("的 了 和 与 及 或 是 在 有 对 为 把 被 这 那 个 中 上 下 要 请 帮 我 看看 怎么 如何".split())


class LocalRag:
    """03-2 不可用时的轻量降级（接口与 wo032.RAGService 对齐）。"""

    name = "local-fallback"

    def __init__(self) -> None:
        self.chunks = jsonl_read(CONFIG.CHUNKS)
        self.graph = nx.MultiDiGraph()
        data = json_read(CONFIG.GRAPH_FILE, default={"nodes": [], "links": []})
        for node in data.get("nodes", []):
            self.graph.add_node(node["id"], **node)
        for link in data.get("links", []):
            self.graph.add_edge(link["source"], link["target"], **link)

    @staticmethod
    def _grams(text: str) -> List[str]:
        text = re.sub(r"\s+", "", text or "")
        grams = [text[i:i + 2] for i in range(max(1, len(text) - 1))]
        return [g for g in grams if g not in STOP]

    def search(self, query: str, top_k: int = 3) -> Dict:
        qgrams = set(self._grams(query))
        scored = []
        for chunk in self.chunks:
            text = chunk.get("text", "")
            grams = set(self._grams(text))
            overlap = len(qgrams & grams)
            score = overlap / max(1, len(qgrams)) * 0.6 + overlap / max(1, len(grams)) * 0.4
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda x: -x[0])
        hits = [{**c, "final_score": round(s, 6), "rerank_score": round(s, 6)}
                for s, c in scored[:top_k]]
        code = self._guess_code(query)
        facts = self.facts_for_code(code) if code else {"found": False, "facts": []}
        return {"hits": hits, "graph": facts, "entities": {"fault_codes": [code] if code else [],
                                                          "components": [], "device_type": ""},
                "cost": {"cny": 0.0, "total_tokens": 0}, "backend": self.name}

    @staticmethod
    def _guess_code(query: str) -> str:
        match = re.search(r"\b(ERR\d{2,}|OC|SF|OL|OH|UV)\b", query.upper())
        return match.group(1) if match else ""

    def facts_for_code(self, code: str) -> Dict:
        node = f"FAULT:{code.upper()}"
        if not self.graph.has_node(node):
            return {"found": False, "facts": []}
        facts = {"fault_code": code, "title": self.graph.nodes[node].get("title", ""),
                 "causes": [], "measures": [], "spares": [], "safety": [], "paths": []}
        for _, dst, data in self.graph.out_edges(node, data=True):
            rel = data.get("rel")
            if rel == "CAUSED_BY":
                cause = self.graph.nodes[dst].get("name", "")
                facts["causes"].append({"name": cause, "evidence": data.get("evidence", "")})
                for _, meas, mdata in self.graph.out_edges(dst, data=True):
                    if mdata.get("rel") == "FIXED_BY":
                        name = self.graph.nodes[meas].get("name", "")
                        facts["measures"].append({"name": name, "evidence": mdata.get("evidence", "")})
                        facts["paths"].append([code, "CAUSED_BY", cause[:40], "FIXED_BY", name[:40]])
                        for _, spare, sdata in self.graph.out_edges(meas, data=True):
                            if sdata.get("rel") == "REQUIRES_PART":
                                facts["spares"].append({
                                    "part_no": self.graph.nodes[spare].get("part_no", ""),
                                    "name": self.graph.nodes[spare].get("name", ""),
                                    "evidence": sdata.get("evidence", "")})
            if rel == "GOVERNED_BY":
                facts["safety"].append({"name": self.graph.nodes[dst].get("name", ""),
                                        "evidence": data.get("evidence", "")})
        return {"found": True, "facts": [facts], "faults": [code], "backend": "local-networkx"}


class RagAdapter:
    """统一检索门面。"""

    def __init__(self, config_name: str = "graphrag", force_local: bool = False) -> None:
        self.config_name = config_name
        self.backend = "local-fallback"
        self.service = None
        if not force_local and Path(CONFIG.WO032_SRC).exists():
            if CONFIG.WO032_SRC not in sys.path:
                sys.path.insert(0, CONFIG.WO032_SRC)
            try:
                from wo032.retrieval.service import RAGService  # type: ignore

                self.service = RAGService(config_name)
                self.backend = "wo032-graphrag" if config_name == "graphrag" else f"wo032-{config_name}"
            except Exception as exc:
                self.backend = f"local-fallback(after:{type(exc).__name__})"
        self.local = None if self.service is not None else LocalRag()

    async def search(self, query: str, top_k: int = 3, use_cache: bool = True) -> Dict:
        if self.service is not None:
            try:
                result = await self.service.answer(query, top_k=top_k, use_cache=use_cache)
                return {
                    "hits": result["hits"], "graph": result["graph"],
                    "entities": result["rewrite"]["entities"],
                    "rewrite": result["rewrite"], "cost": result["cost"],
                    "rag_trace_id": result["trace_id"], "backend": self.backend,
                    "timings": result["timings"], "injections": result["rewrite"].get("injections", []),
                }
            except Exception as exc:
                self.backend = f"local-fallback(after:{type(exc).__name__})"
                self.local = LocalRag()
        local = self.local.search(query, top_k=top_k)
        return {**local, "rewrite": {"normalized_query": query, "entities": local["entities"]},
                "rag_trace_id": "", "timings": {}, "injections": []}

    def graph_facts_for_code(self, code: str) -> Dict:
        if self.service is not None and getattr(self.service, "graph", None) is not None:
            return self.service.graph.facts_for_query({"fault_codes": [code]})
        if self.local is None:
            self.local = LocalRag()
        return self.local.facts_for_code(code)
