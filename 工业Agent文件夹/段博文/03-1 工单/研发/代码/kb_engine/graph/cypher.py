# -*- coding: utf-8 -*-
"""Neo4j 导入：把图谱节点/关系翻译为可执行的 MERGE Cypher。"""
import json
from typing import Dict, List

from ..models import GraphEdge, GraphNode


class CypherGenerator:
    """生成 Neo4j MERGE 语句，所有关系带 evidence / doc_id / anchor。"""

    @staticmethod
    def _escape(value) -> str:
        """转义字符串中的引号与换行。"""
        text = "" if value is None else str(value)
        return text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ")

    def node_statements(self, nodes: List[GraphNode]) -> str:
        """节点 MERGE 语句。"""
        lines = ["// 节点导入（MERGE 保证幂等）"]
        for node in nodes:
            props = {k: v for k, v in node.props.items() if v not in (None, "")}
            props["name"] = node.name
            props["node_id"] = node.node_id
            prop_text = ", ".join(f"{k}: '{self._escape(v)}'" for k, v in props.items())
            lines.append(f"MERGE (n:{node.label} {{node_id: '{node.node_id}'}}) SET n += {{{prop_text}}};")
        return "\n".join(lines)

    def relation_statements(self, edges: List[GraphEdge], nodes: List[GraphNode]) -> str:
        """关系 MERGE 语句（先 MATCH 两端节点）。"""
        id_label = {n.node_id: n.label for n in nodes}
        lines = ["// 关系导入（保留来源证据，可逐条溯源）"]
        for edge in edges:
            s_label = id_label.get(edge.source, "Entity")
            t_label = id_label.get(edge.target, "Entity")
            lines.append(
                f"MATCH (a:{s_label} {{node_id: '{edge.source}'}}), (b:{t_label} {{node_id: '{edge.target}'}}) "
                f"MERGE (a)-[r:{edge.relation} {{edge_id: '{edge.edge_id}'}}]->(b) "
                f"SET r.evidence = '{self._escape(edge.evidence)}', r.doc_id = '{edge.doc_id}', "
                f"r.anchor = '{self._escape(edge.anchor)}';"
            )
        return "\n".join(lines)

    def export(self, nodes: List[GraphNode], edges: List[GraphEdge], path) -> Dict:
        """写出 .cypher 文件与统计信息。"""
        text = "\n".join([
            "// 子工单 03-1 工业故障知识图谱 · Neo4j 导入脚本",
            "// 执行方式：cat graph.cypher | cypher-shell -u neo4j -p <password>",
            "CREATE CONSTRAINT node_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.node_id IS UNIQUE;",
            self.node_statements(nodes),
            self.relation_statements(edges, nodes),
        ])
        from pathlib import Path
        Path(path).write_text(text, encoding="utf-8")
        return {"cypher_bytes": len(text.encode("utf-8")),
                "statements": text.count("MERGE")}
