# -*- coding: utf-8 -*-
"""本地图谱查询：为检索增强提供 1~2 跳关系路径与证据。"""
from collections import defaultdict, deque
from typing import Dict, List

from ..models import GraphEdge, GraphNode
from ..utils import read_json, write_json


class LocalGraph:
    """邻接表图谱，支持实体匹配、邻域扩展与故障路径查询。"""

    def __init__(self, nodes: List[GraphNode], edges: List[GraphEdge]) -> None:
        self.nodes = {n.node_id: n for n in nodes}
        self.edges = edges
        self.adj = defaultdict(list)
        for edge in edges:
            self.adj[edge.source].append((edge.relation, edge.target, edge, "out"))
            self.adj[edge.target].append((edge.relation, edge.source, edge, "in"))

    def match(self, keyword: str) -> List[GraphNode]:
        """按名称包含关系匹配节点（优先精确匹配）。"""
        keyword = keyword.strip().upper()
        exact = [n for n in self.nodes.values() if n.name.upper() == keyword]
        if exact:
            return exact
        return [n for n in self.nodes.values() if keyword and keyword in n.name.upper()]

    def expand(self, seeds: List[str], max_hops: int = 2) -> List[Dict]:
        """从种子节点做 BFS，返回关系路径（含证据）。"""
        visited = set(seeds)
        queue = deque((sid, 0) for sid in seeds)
        paths: List[Dict] = []
        while queue:
            node_id, depth = queue.popleft()
            if depth >= max_hops:
                continue
            for relation, other, edge, direction in self.adj.get(node_id, []):
                if other in visited:
                    continue
                visited.add(other)
                paths.append({
                    "source": self.nodes[node_id].name,
                    "relation": relation,
                    "target": self.nodes[other].name,
                    "direction": direction,
                    "evidence": edge.evidence,
                    "doc_id": edge.doc_id,
                    "anchor": edge.anchor,
                    "hop": depth + 1,
                })
                queue.append((other, depth + 1))
        return paths

    def fault_paths(self, entities: List[str], max_hops: int = 2) -> Dict:
        """针对设备/部件/故障码查询完整的“现象→根因→措施→备件/制度”路径。"""
        seeds = []
        for entity in entities:
            seeds.extend(n.node_id for n in self.match(entity))
        paths = self.expand(list(dict.fromkeys(seeds)), max_hops)
        return {"seed_count": len(seeds), "paths": paths}

    def to_context(self, paths: List[Dict], limit: int = 8) -> str:
        """把关系路径拼成可注入 Prompt 的图谱上下文。"""
        lines = []
        for p in paths[:limit]:
            arrow = "->" if p["direction"] == "out" else "<-"
            lines.append(f"{p['source']} {arrow}[{p['relation']}] {p['target']}（证据：{p['evidence'][:80]}）")
        return "\n".join(lines)

    def save(self, path) -> None:
        """导出节点与关系，供 03-2 直接复用。"""
        write_json(path, {
            "nodes": [n.to_dict() for n in self.nodes.values()],
            "edges": [e.to_dict() for e in self.edges],
        })
