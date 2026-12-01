# -*- coding: utf-8 -*-
"""任务5：Neo4j MERGE Cypher 导出与查询案例。

本机未部署 Neo4j，图谱以 NetworkX 构建并导出可在真实 Neo4j 一键执行的
MERGE 语句；``queries.cypher`` 提供 6 个验收查询案例（故障根因、备件、
安全规程、部件关联、影响面、全路径溯源）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import networkx as nx

QUERY_EXAMPLES = {
    "Q1_故障五元组": """
MATCH (d:Device)-[:CONTAINS]->(c:Component)-[:OCCURS_ON]->(f:FaultCode)
      -[:CAUSED_BY]->(cause:Cause)-[:FIXED_BY]->(m:Measure)-[:REQUIRES_PART]->(s:Spare)
WHERE f.code = $fault_code
RETURN d.name AS device, c.name AS component, f.code AS fault_code,
       cause.name AS root_cause, m.name AS measure, s.name AS spare, s.part_no AS part_no
""",
    "Q2_根因与证据": """
MATCH (f:FaultCode {code: $fault_code})-[r:CAUSED_BY]->(c:Cause)
RETURN c.name AS cause, c.status AS status, r.evidence AS evidence
ORDER BY status
""",
    "Q3_安全规程": """
MATCH (f:FaultCode {code: $fault_code})-[r:GOVERNED_BY]->(s:SafetyRule)
RETURN s.name AS safety_rule, r.evidence AS evidence
""",
    "Q4_部件关联故障": """
MATCH (c:Component)-[:OCCURS_ON]->(f:FaultCode)
WHERE c.name CONTAINS $component
RETURN DISTINCT f.code AS fault_code, f.title AS title
""",
    "Q5_备件影响面": """
MATCH (m:Measure)-[:REQUIRES_PART]->(s:Spare {part_no: $part_no})<-[:REQUIRES_PART]-(m2)
MATCH (cause:Cause)-[:FIXED_BY]->(m2)<-[:CAUSED_BY]-(f:FaultCode)
RETURN DISTINCT f.code AS fault_code, cause.name AS cause, m2.name AS measure
""",
    "Q6_全路径溯源": """
MATCH path = (d:Device)-[:CONTAINS]->(c:Component)-[:OCCURS_ON]->(f:FaultCode)
      -[:CAUSED_BY]->(cause:Cause)-[:FIXED_BY]->(m:Measure)-[:REQUIRES_PART]->(s:Spare)
WHERE f.code = $fault_code
RETURN path, [r IN relationships(path) | r.evidence] AS evidences
""",
}


def _escape(value) -> str:
    """Cypher 字符串转义。"""
    return str(value).replace("\\", "\\\\").replace("'", "\\'")


def graph_to_cypher(graph: nx.MultiDiGraph) -> str:
    """把 NetworkX 图转换为 Neo4j MERGE 语句。"""
    lines = ["// 工单03-1 工业故障知识图谱（五元组）Neo4j 导入脚本",
             "// 节点先行、关系后建，全部使用 MERGE 保证幂等", ""]
    for node_id, data in graph.nodes(data=True):
        label = data.get("label", "Entity")
        props = {k: v for k, v in data.items() if k != "label"}
        props["id"] = node_id
        payload = json.dumps(props, ensure_ascii=False)
        lines.append(f"MERGE (n:{label} {{id: '{_escape(node_id)}'}}) SET n += {payload};")
    lines.append("")
    for src, dst, key, data in graph.edges(keys=True, data=True):
        rel = str(data.get("rel", key)).upper().replace("-", "_")
        props = {k: v for k, v in data.items() if k != "rel"}
        lines.append(f"MATCH (a {{id: '{_escape(src)}'}}), (b {{id: '{_escape(dst)}'}}) "
                     f"MERGE (a)-[:{rel} {json.dumps(props, ensure_ascii=False)}]->(b);")
    return "\n".join(lines)


def write_cypher_files(graph: nx.MultiDiGraph, graph_dir: Path) -> Dict[str, Path]:
    """写出 graph.cypher 与 queries.cypher。"""
    graph_dir = Path(graph_dir)
    graph_dir.mkdir(parents=True, exist_ok=True)
    graph_file = graph_dir / "graph.cypher"
    graph_file.write_text(graph_to_cypher(graph), encoding="utf-8")
    query_file = graph_dir / "queries.cypher"
    blocks = ["// 验收查询案例（参数：$fault_code / $component / $part_no）"]
    for name, cypher in QUERY_EXAMPLES.items():
        blocks.append(f"\n// ---- {name} ----{cypher.strip()}")
    query_file.write_text("\n".join(blocks) + "\n", encoding="utf-8")
    return {"graph": graph_file, "queries": query_file}
