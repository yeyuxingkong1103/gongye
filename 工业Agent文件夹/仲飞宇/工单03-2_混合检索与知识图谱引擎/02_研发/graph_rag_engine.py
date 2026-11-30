#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 任务4 —— Neo4j 知识图谱增强检索。
职责：实体识别→Neo4j实体映射→查根因/维修措施/备件/安全制度→
      与向量检索结果融合→保留关系路径证据。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：Neo4j 为内存图替身；生产环境替换为 neo4j driver + Cypher。
=============================================================================
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from demo_data import KnowledgeBase
from mock_stores import MockNeo4j


@dataclass
class GraphContext:
    """图谱查询结果：实体、根因、措施、备件、安全制度与关系路径证据。"""
    entities: list[str] = field(default_factory=list)
    root_causes: list[str] = field(default_factory=list)
    repairs: list[str] = field(default_factory=list)
    spares: list[str] = field(default_factory=list)
    safety: list[str] = field(default_factory=list)
    evidence_paths: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """序列化为 API 响应结构。"""
        return {"entities": self.entities, "root_causes": self.root_causes,
                "repairs": self.repairs, "spares": self.spares,
                "safety": self.safety, "evidence_paths": self.evidence_paths}


class GraphRAGEngine:
    """图谱增强引擎：把结构化关系证据注入向量 Top-3。"""

    CODE_RE = re.compile(r"ERR\d{2}|(KM|QF)\d|BF|HD\d{3,4}|缺相|过流|过压", re.I)

    def __init__(self, kb: KnowledgeBase, neo4j: MockNeo4j | None = None,
                 graph_weight: float = 0.12) -> None:
        self.kb = kb
        self.neo4j = neo4j or MockNeo4j(kb)
        self.graph_weight = graph_weight

    # ------------------------------------------------------------------
    def recognize_entities(self, query: str) -> list[str]:
        """从标准化 Query 识别故障码、元器件、设备、故障现象实体。"""
        found = [x.upper() for x in self.CODE_RE.findall(query)]
        for c in self.kb.chunks:
            for token in c.fault_codes + c.components:
                if token in query and token not in found:
                    found.append(token)
        for kw in ("IGBT模块", "制动电阻", "热继电器", "PROFINET", "电机"):
            if kw in query and kw not in found:
                found.append(kw)
        return list(dict.fromkeys(found))[:8]

    # ------------------------------------------------------------------
    def query_graph(self, entities: list[str]) -> GraphContext:
        """查询图谱：按关系类型归类尾实体，保留 (头,关系,尾) 路径证据。"""
        ctx = GraphContext(entities=entities)
        for ent in entities:
            # 3 跳覆盖"故障码→根因→维修措施→备件/安全制度"完整链路
            for path in self.neo4j.expand(ent, hops=3):
                ctx.evidence_paths.append(path)
                tail, rel = path["tail"], path["rel"]
                bucket = {
                    "根因": ctx.root_causes, "维修措施": ctx.repairs,
                    "需要备件": ctx.spares, "安全制度": ctx.safety,
                }.get(rel)
                if bucket is not None and tail not in bucket:
                    bucket.append(tail)
        return ctx

    # ------------------------------------------------------------------
    def fuse(self, vector_top3: list[dict[str, Any]],
             ctx: GraphContext) -> list[dict[str, Any]]:
        """图谱证据融合：命中备件/部件的候选加分，并挂载证据路径。"""
        bonus_terms = set(ctx.spares + ctx.entities)
        fused = []
        for item in vector_top3:
            c = self.kb.get_chunk(item["chunk_id"])
            terms = set(c.spares + c.components + c.fault_codes) if c else set()
            overlap = len(bonus_terms & terms)
            score = item.get("rerank_score", item.get("rrf_score", 0))
            new_score = score + self.graph_weight * overlap
            fused.append({**item, "fused_score": round(new_score, 4),
                          "graph_overlap": overlap,
                          "graph_evidence": ctx.evidence_paths[:6]})
        return sorted(fused, key=lambda x: x["fused_score"], reverse=True)

    # ------------------------------------------------------------------
    def enhance(self, query: str,
                vector_top3: list[dict[str, Any]]) -> dict[str, Any]:
        """端到端图谱增强：识别→查询→融合，返回 Top-3 与图谱上下文。"""
        entities = self.recognize_entities(query)
        ctx = self.query_graph(entities)
        return {"top3": self.fuse(vector_top3, ctx), "graph": ctx.to_dict()}


__all__ = ["GraphRAGEngine", "GraphContext"]
