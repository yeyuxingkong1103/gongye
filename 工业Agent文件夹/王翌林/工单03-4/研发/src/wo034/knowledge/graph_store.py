# -*- coding: utf-8 -*-
"""知识图谱：Neo4j 语义，本机降级为轻量属性图（JSON 持久化）。

节点：Case / Device / FaultCode / RootCause / Spare
关系：Case-ABOUT->Device、Case-HAS_CODE->FaultCode、Case-CAUSED_BY->RootCause、
      Case-USED_SPARE->Spare、Case-SIMILAR_TO->Case（同故障码）
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import json_read, json_write, sha1_text


class GraphStore:
    """可快照/回滚的属性图存储。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else CONFIG.KNOWLEDGE_DIR / "graph" / "graph.json"
        self.nodes: Dict[str, Dict] = {}
        self.edges: List[Dict] = []
        self._load()

    def _load(self) -> None:
        data = json_read(self.path, default={}) or {}
        self.nodes = data.get("nodes") or {}
        self.edges = data.get("edges") or []

    def save(self) -> None:
        json_write(self.path, {"backend": "property-graph-json",
                               "nodes": self.nodes, "edges": self.edges})

    @staticmethod
    def _node_id(kind: str, value: str) -> str:
        return f"{kind}:{sha1_text(str(value))[:12]}"

    def _upsert(self, kind: str, label: str) -> str:
        node_id = self._node_id(kind, label)
        self.nodes[node_id] = {"id": node_id, "type": kind, "label": str(label)[:200]}
        return node_id

    def add_case(self, case: Dict) -> Dict:
        case_node = self._upsert("Case", case["case_id"])
        self.nodes[case_node]["properties"] = {
            "fault_code": case.get("fault_code"), "device_id": case.get("device_id"),
            "version": case.get("version"), "workorder_id": case.get("workorder_id")}
        relations = []
        if case.get("device_id"):
            relations.append(("ABOUT", self._upsert("Device", case["device_id"])))
        if case.get("fault_code"):
            relations.append(("HAS_CODE", self._upsert("FaultCode", case["fault_code"])))
        if case.get("confirmed_root_cause"):
            relations.append(("CAUSED_BY",
                              self._upsert("RootCause", case["confirmed_root_cause"])))
        for spare in case.get("replaced_spares") or []:
            part_no = spare.get("part_no") if isinstance(spare, dict) else str(spare)
            if part_no:
                relations.append(("USED_SPARE", self._upsert("Spare", part_no)))
        added = []
        for relation, target in relations:
            edge = {"source": case_node, "relation": relation, "target": target}
            if edge not in self.edges:
                self.edges.append(edge)
                added.append(edge)
        # 同故障码案例互联（相似案例召回）
        for node in self.nodes.values():
            if node["type"] == "Case" and node["id"] != case_node:
                if (node.get("properties") or {}).get("fault_code") == case.get("fault_code"):
                    for source, target in ((case_node, node["id"]), (node["id"], case_node)):
                        edge = {"source": source, "relation": "SIMILAR_TO", "target": target}
                        if edge not in self.edges:
                            self.edges.append(edge)
        self.save()
        return {"case_node": case_node, "edges_added": len(added)}

    def neighbors(self, node_id: str) -> List[Dict]:
        rows = []
        for edge in self.edges:
            if edge["source"] == node_id:
                rows.append({"relation": edge["relation"], "node": self.nodes.get(edge["target"])})
        return rows

    def snapshot(self) -> Dict:
        return json.loads(json.dumps({"nodes": self.nodes, "edges": self.edges},
                                     ensure_ascii=False))

    def restore(self, snapshot: Dict) -> None:
        self.nodes = json.loads(json.dumps(snapshot.get("nodes") or {}, ensure_ascii=False))
        self.edges = json.loads(json.dumps(snapshot.get("edges") or [], ensure_ascii=False))
        self.save()

    def stats(self) -> Dict:
        kinds: Dict[str, int] = {}
        for node in self.nodes.values():
            kinds[node["type"]] = kinds.get(node["type"], 0) + 1
        relations: Dict[str, int] = {}
        for edge in self.edges:
            relations[edge["relation"]] = relations.get(edge["relation"], 0) + 1
        return {"backend": "property-graph-json", "nodes": len(self.nodes),
                "edges": len(self.edges), "node_types": kinds,
                "relations": relations, "path": str(self.path)}
