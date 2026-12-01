# -*- coding: utf-8 -*-
"""图谱构建：生成 Cypher 批量导入语句，支持 2 跳查询与快照。"""
import json
from collections import defaultdict


def to_cypher(triples):
    lines = ["// 自动生成：IFD-Agent 设备故障知识图谱", "CREATE CONSTRAINT IF NOT EXISTS FOR (e:Entity) REQUIRE e.name IS UNIQUE;"]
    for t in triples:
        h = t["head"].replace('"', "'")
        r = t["relation"].replace('"', "'")
        tl = t["tail"].replace('"', "'")
        lines.append(f'MERGE (a:Entity {{name:"{h}"}}) MERGE (b:Entity {{name:"{tl}"}}) '
                     f'MERGE (a)-[x:{r}]->(b) SET x.confidence={t["confidence"]}, x.source="{t["source_chunk"]}";')
    return "\n".join(lines)


def build_index(triples):
    idx = defaultdict(list)
    for t in triples:
        idx[t["head"]].append((t["relation"], t["tail"], t["confidence"], t["source_chunk"]))
    return idx


def expand(idx, entity, hops=2, min_conf=0.6):
    """从实体出发做 hops 跳扩展，返回路径列表。"""
    paths, frontier = [], [(entity, [], 1.0)]
    for _ in range(hops):
        nxt = []
        for node, path, conf in frontier:
            for rel, tail, c, chunk in idx.get(node, []):
                if c < min_conf:
                    continue
                p = path + [{"from": node, "rel": rel, "to": tail, "confidence": c, "source": chunk}]
                paths.append(p)
                nxt.append((tail, p, conf * c))
        frontier = nxt
        if len(paths) > 60:
            break
    paths.sort(key=lambda p: -p[-1]["confidence"])
    return paths[:20]
