# -*- coding: utf-8 -*-
"""
工业故障知识图谱模块（对应工单 03-1 任务 5 / 03-2 任务 4）
----------------------------------------------------------
- LocalGraphStore: 本地属性图（节点/边/来源证据），支持按设备、故障码、根因的
  多跳推理，输出推理路径，供增强检索与诊断 Agent 使用。
- Neo4j 适配：导出 MERGE Cypher 脚本；生产环境执行 `scripts/load_neo4j.py` 导入。
  本地未安装 Neo4j 时全部能力由内存图提供，保证演示可运行且可解释。
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.config import get_settings
from app.core.storage import JsonLite

NODE_LABELS = {
    "device": "Device", "fault": "FaultCode", "root_cause": "RootCause",
    "measure": "Measure", "spare": "Spare", "safety": "SafetyRule",
    "case": "FaultCase",
}


class LocalGraphStore:
    """轻量属性图：节点去重、边保留来源证据，支持多跳查询。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.path = settings.graph_dir / "graph.json"
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Dict[str, Any]] = []
        self._load()

    # ---------------- 构建 ----------------
    def _node_id(self, label: str, key: str) -> str:
        return f"{label}:{key}"

    def add_node(self, label: str, key: str, **props: Any) -> str:
        node_id = self._node_id(label, key)
        node = self.nodes.setdefault(node_id, {"id": node_id, "label": label, "key": key,
                                                "props": {}})
        node["props"].update({k: v for k, v in props.items() if v is not None})
        return node_id

    def add_edge(self, from_id: str, relation: str, to_id: str,
                 evidence: Optional[Dict[str, Any]] = None) -> None:
        signature = (from_id, relation, to_id)
        for edge in self.edges:
            if (edge["from"], edge["relation"], edge["to"]) == signature:
                if evidence:
                    edge.setdefault("evidence", []).append(evidence)
                return
        self.edges.append({"from": from_id, "relation": relation, "to": to_id,
                           "evidence": [evidence] if evidence else []})

    def build(self, triples: List[Dict[str, Any]]) -> Dict[str, Any]:
        """由五元组构建图谱；所有实体保留 source_doc / source_section 可溯源。"""
        self.nodes, self.edges = {}, []
        for t in triples:
            source = {"source_doc": t.get("source_doc"), "source_section": t.get("source_section"),
                      "case_id": t.get("case_id"), "confidence": t.get("confidence")}
            dev = self.add_node("device", t["device"], name=t["device"], source=source)
            fault = self.add_node("fault", t["fault_code"], code=t["fault_code"],
                                  name=t["fault_name"], source=source)
            cause = self.add_node("root_cause", (t["root_cause"] or "")[:120],
                                  text=t["root_cause"], source=source)
            measure = self.add_node("measure", (t["measure"] or "")[:120],
                                    text=t["measure"], source=source)
            self.add_edge(dev, "HAS_FAULT", fault, source)
            self.add_edge(fault, "CAUSED_BY", cause, source)
            self.add_edge(cause, "SOLVED_BY", measure, source)
            if t.get("spare"):
                part = t["spare"]
                spare = self.add_node("spare", part["part_no"], name=part["name"],
                                      stock=part.get("stock"), safety_stock=part.get("safety_stock"),
                                      source=source)
                self.add_edge(measure, "REQUIRES", spare, source)
            if t.get("safety_rule"):
                rule = t["safety_rule"]
                safety = self.add_node("safety", rule["rule_id"], text=rule["text"],
                                       is_loto=rule.get("is_loto"), source=source)
                self.add_edge(fault, "GOVERNED_BY", safety, source)
        self.save()
        return self.stats()

    def save(self) -> None:
        JsonLite.write(self.path, {"nodes": list(self.nodes.values()), "edges": self.edges})

    def _load(self) -> None:
        payload = JsonLite.read(self.path, {"nodes": [], "edges": []})
        self.nodes = {n["id"]: n for n in payload.get("nodes", [])}
        self.edges = payload.get("edges", [])

    # ---------------- 查询 ----------------
    def _out_edges(self, node_id: str, relation: Optional[str] = None) -> List[Dict[str, Any]]:
        return [e for e in self.edges if e["from"] == node_id
                and (relation is None or e["relation"] == relation)]

    def _nodes_by_label(self, label: str) -> List[Dict[str, Any]]:
        return [n for n in self.nodes.values() if n["label"] == label]

    def find_fault(self, code: str) -> List[Dict[str, Any]]:
        """按故障码精确定位（支持大小写与短码）。"""
        code_key = code.upper().strip()
        results = []
        for node in self._nodes_by_label("fault"):
            if node["key"].upper() == code_key:
                results.append(self._expand_fault(node))
        return results

    def find_by_keyword(self, keyword: str, limit: int = 5) -> List[Dict[str, Any]]:
        """模糊匹配设备/故障名称/根因文本，返回候选故障子图。"""
        if not keyword:
            return []
        keyword = keyword.upper()
        results = []
        for node in self._nodes_by_label("fault"):
            haystack = f"{node['key']}{node['props'].get('name', '')}".upper()
            if keyword in haystack:
                results.append(self._expand_fault(node))
            if len(results) >= limit:
                break
        if not results:
            for node in self._nodes_by_label("root_cause"):
                if keyword in str(node["props"].get("text", "")).upper():
                    for edge in self.edges:
                        if edge["to"] == node["id"] and edge["relation"] == "CAUSED_BY":
                            fault = self.nodes.get(edge["from"])
                            if fault:
                                results.append(self._expand_fault(fault))
                    if len(results) >= limit:
                        break
        return results

    def _expand_fault(self, fault_node: Dict[str, Any]) -> Dict[str, Any]:
        """展开 设备→故障码→根因→措施→备件/安全制度 的完整证据路径。"""
        causes, measures, spares, safety = [], [], [], []
        paths: List[List[str]] = []
        for edge in self._out_edges(fault_node["id"], "CAUSED_BY"):
            cause = self.nodes.get(edge["to"])
            if not cause:
                continue
            causes.append(cause["props"].get("text", cause["key"]))
            for m_edge in self._out_edges(cause["id"], "SOLVED_BY"):
                measure = self.nodes.get(m_edge["to"])
                if not measure:
                    continue
                measures.append(measure["props"].get("text", measure["key"]))
                for s_edge in self._out_edges(measure["id"], "REQUIRES"):
                    spare = self.nodes.get(s_edge["to"])
                    if spare:
                        spares.append({**spare["props"], "part_no": spare["key"]})
                        paths.append([fault_node["key"], cause["key"][:20],
                                      measure["key"][:20], spare["key"]])
        for s_edge in self._out_edges(fault_node["id"], "GOVERNED_BY"):
            rule = self.nodes.get(s_edge["to"])
            if rule:
                safety.append({**rule["props"], "rule_id": rule["key"]})
                paths.append([fault_node["key"], "GOVERNED_BY", rule["key"]])
        devices = [self.nodes[e["from"]]["props"].get("name")
                   for e in self.edges
                   if e["to"] == fault_node["id"] and e["relation"] == "HAS_FAULT"
                   and e["from"] in self.nodes]
        return {
            "fault_code": fault_node["key"],
            "fault_name": fault_node["props"].get("name"),
            "devices": [d for d in devices if d],
            "root_causes": list(dict.fromkeys(c for c in causes if c)),
            "measures": list(dict.fromkeys(m for m in measures if m)),
            "spares": self._dedupe(spares, "part_no"),
            "safety_rules": self._dedupe(safety, "rule_id"),
            "source": fault_node["props"].get("source"),
            "paths": paths[:6],
        }

    @staticmethod
    def _dedupe(items: List[Dict[str, Any]], key: str) -> List[Dict[str, Any]]:
        seen: Set[str] = set()
        out = []
        for item in items:
            value = str(item.get(key))
            if value not in seen:
                seen.add(value)
                out.append(item)
        return out

    def neighbors(self, node_id: str, depth: int = 2) -> Dict[str, Any]:
        """返回以某节点为中心的邻域子图（前端图谱可视化使用）。"""
        visited: Set[str] = {node_id}
        frontier = {node_id}
        edges: List[Dict[str, Any]] = []
        for _ in range(depth):
            next_frontier: Set[str] = set()
            for e in self.edges:
                if e["from"] in frontier or e["to"] in frontier:
                    edges.append(e)
                    for nid in (e["from"], e["to"]):
                        if nid not in visited:
                            visited.add(nid)
                            next_frontier.add(nid)
            frontier = next_frontier
            if not frontier:
                break
        return {
            "nodes": [self.nodes[n] for n in visited if n in self.nodes],
            "edges": edges,
            "focus": node_id,
        }

    def stats(self) -> Dict[str, Any]:
        by_label: Dict[str, int] = defaultdict(int)
        for node in self.nodes.values():
            by_label[node["label"]] += 1
        relations: Dict[str, int] = defaultdict(int)
        for edge in self.edges:
            relations[edge["relation"]] += 1
        return {"node_count": len(self.nodes), "edge_count": len(self.edges),
                "labels": dict(by_label), "relations": dict(relations),
                "storage": "local-json (Neo4j 兼容 Cypher 见 runtime/graph/import.cypher)"}

    def export_cypher(self, cypher: str, path: Optional[Path] = None) -> Path:
        target = path or (get_settings().graph_dir / "import.cypher")
        target.write_text(cypher, encoding="utf-8")
        return target


class GraphQueryHelper:
    """从自然语言 Query 中识别故障码/设备，映射到图谱实体并生成增强证据。"""

    def __init__(self, graph: Optional[LocalGraphStore] = None) -> None:
        self.graph = graph or LocalGraphStore()

    def infer(self, query: str, limit: int = 3) -> Dict[str, Any]:
        codes = re.findall(r"\b(ERR\d{2}|BF|SF/ERR)\b", query.upper())
        results: List[Dict[str, Any]] = []
        for code in dict.fromkeys(codes):
            results.extend(self.graph.find_fault(code))
        if not results:
            devices = re.findall(r"(变频器|伺服|PLC|电机|接触器|编码器|传感器|门机)", query)
            for device in dict.fromkeys(devices):
                for node in self.graph._nodes_by_label("fault"):
                    if device in str(node["props"].get("name", "")):
                        results.append(self.graph._expand_fault(node))
                        break
        return {
            "matched_codes": list(dict.fromkeys(codes)),
            "results": results[:limit],
            "relations": sum(len(r.get("paths", [])) for r in results[:limit]),
        }
