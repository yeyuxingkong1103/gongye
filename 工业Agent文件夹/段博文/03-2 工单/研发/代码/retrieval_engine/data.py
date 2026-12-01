# -*- coding: utf-8 -*-
"""知识库加载：直接消费 03-1 的交付产物（子块 / 父块 / 金标 / 图谱）。"""
from collections import defaultdict, deque
from typing import Dict, List

from . import config
from .utils import read_json, read_jsonl


class GraphIndex:
    """本地图谱索引：实体匹配、1~2 跳扩展与证据路径。"""

    def __init__(self, data: Dict) -> None:
        self.nodes = {n["node_id"]: n for n in data.get("nodes", [])}
        self.edges = data.get("edges", [])
        self.adj = defaultdict(list)
        for edge in self.edges:
            self.adj[edge["source"]].append((edge["relation"], edge["target"], edge, "out"))
            self.adj[edge["target"]].append((edge["relation"], edge["source"], edge, "in"))

    def match(self, keyword: str) -> List[Dict]:
        """按名称匹配实体，优先精确匹配。"""
        keyword = (keyword or "").strip().upper()
        if not keyword:
            return []
        exact = [n for n in self.nodes.values() if n["name"].upper() == keyword]
        return exact or [n for n in self.nodes.values() if keyword in n["name"].upper()]

    def expand(self, names: List[str], max_hops: int = 2, limit: int = 30) -> List[Dict]:
        """从实体出发做 BFS，返回带证据的关系路径。"""
        seeds = []
        for name in names:
            seeds.extend(n["node_id"] for n in self.match(name))
        if not seeds:
            return []
        visited, queue = set(seeds), deque((sid, 0) for sid in seeds)
        paths = []
        while queue and len(paths) < limit:
            node_id, depth = queue.popleft()
            if depth >= max_hops:
                continue
            for relation, other, edge, direction in self.adj.get(node_id, []):
                if other in visited:
                    continue
                visited.add(other)
                paths.append({
                    "source": self.nodes[node_id]["name"], "relation": relation,
                    "target": self.nodes[other]["name"], "direction": direction,
                    "evidence": edge.get("evidence", ""), "doc_id": edge.get("doc_id", ""),
                    "anchor": edge.get("anchor", ""), "hop": depth + 1,
                })
                queue.append((other, depth + 1))
        return paths

    def names_for_chunks(self, names: List[str]) -> List[str]:
        """把查询实体扩展为一组可用于文本匹配的名称。"""
        expanded = set(names)
        for name in names:
            for node in self.match(name):
                expanded.add(node["name"])
        return [n for n in expanded if len(n) >= 2]


class KnowledgeBase:
    """03-1 知识快照的统一入口。"""

    def __init__(self, kb_dir=None) -> None:
        kb_dir = kb_dir or config.KB_DIR
        self.children: List[Dict] = read_jsonl(kb_dir / "children.jsonl")
        self.parents: Dict[str, Dict] = {p["chunk_id"]: p for p in read_json(kb_dir / "parents.json", [])}
        self.fixed_chunks: List[Dict] = read_jsonl(kb_dir / "fixed_chunks.jsonl")
        self.golden: List[Dict] = read_json(kb_dir / "golden_set.json", [])
        self.items: Dict[str, Dict] = {i["item_id"]: i for i in read_jsonl(kb_dir / "items.jsonl")}
        self.graph = GraphIndex(read_json(kb_dir / "graph.json", {}))
        self.source_manifest = read_json(kb_dir / "source_manifest.json", {})

    def parent_of(self, child: Dict) -> Dict:
        """子块回填父块；找不到时退回子块本身。"""
        return self.parents.get(child.get("parent_id")) or child

    def item_of(self, chunk: Dict) -> Dict:
        """根据块元数据取知识条目。"""
        return self.items.get((chunk.get("meta") or {}).get("item_id", ""), {})

    def docs_titles(self) -> Dict[str, str]:
        """doc_id → 文档标题。"""
        titles = {}
        for chunk in self.children:
            titles.setdefault(chunk["doc_id"], (chunk.get("meta") or {}).get("doc_title", ""))
        return titles
