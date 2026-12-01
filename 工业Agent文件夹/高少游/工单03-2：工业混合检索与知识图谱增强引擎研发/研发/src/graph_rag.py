# -*- coding: utf-8 -*-
"""GraphRAG：从命中实体 2 跳扩展，补充部件/备件/安全条款。"""
from src.graph_rag_index import INDEX

DEFAULT_ENTITIES = ["ERR04", "IGBT 模块", "ERR02", "ERR21", "BF", "LOTO"]


def expand(entities=None, hops=2, min_conf=0.6):
    entities = entities or DEFAULT_ENTITIES
    out = []
    for e in entities:
        for path in INDEX.expand(e, hops=hops, min_conf=min_conf)[:3]:
            out.append({"start": e, "path": path})
    return out
