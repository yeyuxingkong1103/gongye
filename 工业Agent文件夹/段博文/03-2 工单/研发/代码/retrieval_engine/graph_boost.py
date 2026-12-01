# -*- coding: utf-8 -*-
"""图谱增强召回：实体 → 1~2 跳关系 → 名称匹配候选块。

典型链路：
    查询“主起升跳闸 ERR04”
      → 实体 {主起升, ERR04}
      → 图谱 HAS_SYMPTOM / CAUSED_BY / RESOLVED_BY 两跳
      → 得到“过流”“变频器”“复位操作”等标准名
      → 在候选块正文中匹配这些名字，作为第三路召回。

图谱只做“旁证”，不单独决定排序，因此图谱路权重低于 Dense/BM25。
"""
from typing import Dict, List

from .data import GraphIndex


class GraphBooster:
    """把图谱关系转成候选块排序。"""

    def __init__(self, graph: GraphIndex, max_hops: int = 2, limit: int = 40) -> None:
        self.graph = graph
        self.max_hops = max_hops
        self.limit = limit

    def _name_weights(self, entities: List[str]) -> Dict[str, float]:
        """实体与关系两端名称 → 权重（起点 1.0，1 跳 0.8，2 跳 0.55）。"""
        weights: Dict[str, float] = {}
        for name in self.graph.names_for_chunks(entities):
            weights[name] = max(weights.get(name, 0.0), 1.0)
        for path in self.graph.expand(entities, self.max_hops, self.limit):
            weight = 0.8 if path["hop"] == 1 else 0.55
            for key in ("source", "target"):
                name = path[key]
                if len(name) >= 2:
                    weights[name] = max(weights.get(name, 0.0), weight)
        return weights

    def rank(self, entities: List[str], chunks: List[dict], limit: int = None) -> List[dict]:
        """返回 [{chunk, score, rank}]；没有实体或图谱时返回空列表。"""
        limit = limit or self.limit
        if not entities:
            return []
        weights = self._name_weights(entities)
        if not weights:
            return []
        scored = []
        for chunk in chunks:
            text = chunk["text"]
            section = chunk.get("section", "")
            score = 0.0
            for name, weight in weights.items():
                if name in text:
                    score += weight
                elif name in section:
                    score += weight * 0.5
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: -item[0])
        return [{"chunk": chunk, "score": round(score, 3), "rank": rank}
                for rank, (score, chunk) in enumerate(scored[:limit], start=1)]
