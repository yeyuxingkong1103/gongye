# -*- coding: utf-8 -*-
"""Trace 存储：span 树重建、自耗时、慢请求 TopN。"""
from collections import defaultdict
import json


def build_tree(spans):
    by_id = {s["span_id"]: dict(s, children=[]) for s in spans}
    roots = []
    for s in by_id.values():
        pid = s.get("parent_id")
        if pid and pid in by_id:
            by_id[pid]["children"].append(s)
        else:
            roots.append(s)

    def self_time(node):
        child = sum(c.get("duration_ms", 0) for c in node["children"])
        node["self_ms"] = round(node.get("duration_ms", 0) - child, 2)
        for c in node["children"]:
            self_time(c)
    for r in roots:
        self_time(r)
    return roots


def slowest(spans, k=5):
    flat = []
    for s in spans:
        pid = s.get("parent_id")
        child = sum(x.get("duration_ms", 0) for x in spans if x.get("parent_id") == s["span_id"])
        flat.append({"span_id": s["span_id"], "name": s["name"],
                     "duration_ms": s.get("duration_ms", 0),
                     "self_ms": round(s.get("duration_ms", 0) - child, 2)})
    flat.sort(key=lambda x: -x["self_ms"])
    return flat[:k]
