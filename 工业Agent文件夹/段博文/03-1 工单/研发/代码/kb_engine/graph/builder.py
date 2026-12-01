# -*- coding: utf-8 -*-
"""知识图谱构建：实体、关系、来源证据与去重校验。

节点标签：
- Device 设备类别/实例、Part 部件/元器件、Symptom 故障现象、FaultCode 故障码、
  Cause 根本原因、Action 维修措施、Spare 备件、Policy 安全制度、Drawing 图纸。
关系（五元组展开）：
- (Device)-[:HAS_SYMPTOM]->(Symptom)-[:HAS_CODE]->(FaultCode)
- (Symptom)-[:CAUSED_BY]->(Cause)-[:RESOLVED_BY]->(Action)
- (Action)-[:REQUIRES]->(Spare) / (Action)-[:SUBJECT_TO]->(Policy)
"""
import re
from typing import Dict, List, Tuple

from ..models import GraphEdge, GraphNode, KnowledgeItem
from ..utils import short_hash


class GraphBuilder:
    """从知识条目与图纸识别结果构建图谱。"""

    def __init__(self) -> None:
        self.nodes: Dict[str, GraphNode] = {}
        self.edges: Dict[str, GraphEdge] = {}

    def _node(self, label: str, name: str, props: Dict = None) -> str:
        """按“标签+名称”幂等创建节点。"""
        name = (name or "").strip()
        node_id = f"{label}-{short_hash(label + name, 10)}"
        if node_id not in self.nodes:
            self.nodes[node_id] = GraphNode(node_id=node_id, label=label, name=name,
                                            props=props or {})
        else:
            self.nodes[node_id].props.update(props or {})
        return node_id

    def _edge(self, source: str, target: str, relation: str, evidence: str,
              doc_id: str = "", anchor: str = "") -> None:
        """按“起点+终点+关系”幂等创建关系，并保留证据。"""
        edge_id = f"E-{short_hash(source + target + relation, 12)}"
        if edge_id in self.edges:
            return
        self.edges[edge_id] = GraphEdge(
            edge_id=edge_id, source=source, target=target, relation=relation,
            evidence=(evidence or "")[:300], doc_id=doc_id, anchor=anchor,
        )

    def build(self, items: List[KnowledgeItem], drawings: List[Dict]) -> Tuple[List[GraphNode], List[GraphEdge]]:
        """构建全图并做关系校验（空名称、自环剔除）。"""
        for item in items:
            if item.item_type == "fault_case":
                self._add_fault_case(item)
            elif item.item_type == "spare_part":
                self._node("Spare", item.title,
                           {"model": item.fields.get("model"), "stock": item.fields.get("stock"),
                            "safety_stock": item.fields.get("safety_stock"),
                            "abc": item.fields.get("abc")})
            elif item.item_type == "check_rule":
                device = self._node("Device", item.fields.get("device_class", "通用"))
                rule = self._node("Policy", item.title, {"type": "点检规则",
                                                        "normal_range": item.fields.get("normal_range")})
                self._edge(device, rule, "HAS_CHECK_RULE", item.evidence, item.source_doc_id, item.source_anchor)
            elif item.item_type == "device":
                dev = self._node("Device", item.title,
                                 {"code": item.fields.get("device_code"), "model": item.fields.get("model"),
                                  "location": item.fields.get("location")})
                self._edge(dev, self._node("Device", self._device_class(item)), "INSTANCE_OF",
                           item.evidence, item.source_doc_id, item.source_anchor)
            elif item.item_type == "policy":
                node = self._node("Policy", item.title, {"rule": item.fields.get("rule") or item.fields.get("content")})
                self._edge(node, self._node("Policy", "电气安全规程"), "PART_OF",
                           item.evidence, item.source_doc_id, item.source_anchor)
        for drawing in drawings:
            self._add_drawing(drawing)
        self._validate()
        return list(self.nodes.values()), list(self.edges.values())

    def _add_fault_case(self, item: KnowledgeItem) -> None:
        """单个故障案例展开为五元组路径。"""
        device = self._node("Device", item.fields.get("equipment_category") or "通用电气")
        symptom = self._node("Symptom", item.title, {"phenomenon": item.fields.get("现象")})
        cause = self._node("Cause", item.fields.get("根本原因") or f"{item.title}根因待确认")
        action = self._node("Action", item.fields.get("处理方案") or f"{item.title}措施待确认")
        self._edge(device, symptom, "HAS_SYMPTOM", item.evidence, item.source_doc_id, item.source_anchor)
        self._edge(symptom, cause, "CAUSED_BY", item.evidence, item.source_doc_id, item.source_anchor)
        self._edge(cause, action, "RESOLVED_BY", item.evidence, item.source_doc_id, item.source_anchor)
        for code in item.fields.get("components", []):
            part = self._node("Part", code)
            self._edge(device, part, "HAS_PART", item.evidence, item.source_doc_id, item.source_anchor)
            self._edge(part, symptom, "RELATED_SYMPTOM", item.evidence, item.source_doc_id, item.source_anchor)
        for code in item.fields.get("fault_codes", []):
            fault = self._node("FaultCode", code)
            self._edge(symptom, fault, "HAS_CODE", item.evidence, item.source_doc_id, item.source_anchor)
        for spare in item.fields.get("spare_parts", []):
            self._edge(action, self._node("Spare", spare), "REQUIRES",
                       item.evidence, item.source_doc_id, item.source_anchor)
        for rule in item.fields.get("safety_rules", []):
            self._edge(action, self._node("Policy", rule), "SUBJECT_TO",
                       item.evidence, item.source_doc_id, item.source_anchor)

    def _add_drawing(self, drawing: Dict) -> None:
        """图纸：元器件节点 + 连接关系。"""
        node_ids = {}
        for comp in drawing.get("components", []):
            node_ids[comp["code"]] = self._node(
                "Part", comp["code"], {"type": comp.get("type"), "name": comp.get("name"),
                                       "drawing": drawing["drawing_id"]})
        for edge in drawing.get("connections", []):
            if edge["from"] in node_ids and edge["to"] in node_ids:
                self._edge(node_ids[edge["from"]], node_ids[edge["to"]], "CONNECTS",
                           f"{drawing['title']}：{edge['from']}{edge['direction']}{edge['to']}",
                           drawing["doc_id"], drawing["title"])

    @staticmethod
    def _device_class(item: KnowledgeItem) -> str:
        """从设备名称推断设备大类。"""
        name = item.title + str(item.fields.get("model"))
        for key in ["变频器", "伺服", "电机", "PLC", "交换机", "光幕"]:
            if key in name:
                return "PLC" if key == "PLC" else key
        return "通用电气"

    def _validate(self) -> None:
        """关系校验：去掉名称空白的节点与自环边。"""
        bad_nodes = {nid for nid, n in self.nodes.items() if not n.name}
        for nid in bad_nodes:
            self.nodes.pop(nid, None)
        for eid in list(self.edges):
            edge = self.edges[eid]
            if edge.source == edge.target or edge.source in bad_nodes or edge.target in bad_nodes:
                self.edges.pop(eid)

    def stats(self) -> Dict:
        """图谱规模统计。"""
        by_label: Dict[str, int] = {}
        for node in self.nodes.values():
            by_label[node.label] = by_label.get(node.label, 0) + 1
        by_rel: Dict[str, int] = {}
        for edge in self.edges.values():
            by_rel[edge.relation] = by_rel.get(edge.relation, 0) + 1
        return {"node_count": len(self.nodes), "edge_count": len(self.edges),
                "nodes_by_label": by_label, "edges_by_relation": by_rel}
