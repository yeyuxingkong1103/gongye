# -*- coding: utf-8 -*-
"""工业故障知识图谱（五元组抽取 + 子图查询 + Cypher 导出）。

五元组：设备 -[HAS_FAULT]-> 故障码 -[ROOT_CAUSE]-> 根因
       故障码 -[REPAIR]-> 维修措施 -[REQUIRES]-> 备件
       故障码 -[GOVERNED_BY]-> 安全规程

本交付在无 Neo4j 服务时使用内存图实现同构查询，并生成可直接执行的
MERGE Cypher；配置 NEO4J_URI 后可切换 ``Neo4jBackend`` 落库（接口一致）。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List

from src.core.models import Chunk

SECTION_RE = r"\*\*{name}\*\*[：:]\s*(.*?)(?=\n-\s*\*\*|\n#{{1,6}}\s|\Z)"
SPARE_RE = re.compile(r"\b(SP-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
FAULT_RE = re.compile(r"\b(ERR\d{2,3})\b")


def _node_id(prefix: str, name: str) -> str:
    return f"{prefix}:{hashlib.md5(name.encode('utf-8')).hexdigest()[:10]}"


class KnowledgeGraph:
    """工业故障知识图谱（内存实现）。"""

    def __init__(self) -> None:
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Dict[str, Any]] = []
        self._edge_keys = set()

    # ------------------------------------------------------------------
    def _add_node(self, prefix: str, name: str, label: str, props: Dict[str, Any] | None = None) -> str:
        nid = _node_id(prefix, name)
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, "label": label, "name": name, "props": props or {}}
        return nid

    def _add_edge(self, source: str, relation: str, target: str, evidence: Dict[str, Any]) -> None:
        key = (source, relation, target)
        if key in self._edge_keys:
            return
        self._edge_keys.add(key)
        self.edges.append({"source": source, "relation": relation, "target": target, "evidence": evidence})

    # ------------------------------------------------------------------
    @staticmethod
    def _extract_section(text: str, name: str) -> str:
        m = re.search(SECTION_RE.format(name=name), text, re.S)
        return m.group(1).strip() if m else ""

    def build_from_chunks(self, chunks: List[Chunk]) -> Dict[str, int]:
        """从案例类 Chunk 中抽取实体与关系。"""
        for chunk in chunks:
            text = chunk.text
            if "案例" not in text or ("根本原因" not in text and "处理方案" not in text):
                continue
            codes = FAULT_RE.findall(text)
            if not codes:
                continue
            code = codes[0]
            evidence = {"source": chunk.source, "section": chunk.section,
                        "chunk_id": chunk.chunk_id, "data_status": chunk.data_status}
            # 设备名优先使用业务可识别的整机名，避免只取到"变频器"这类部件词
            device_name = chunk.device or "工业设备"
            for candidate in ("港口门机主起升机构", "港口门机", "门机", "主起升",
                              "皮带机", "行车", "空压机"):
                if candidate in text:
                    device_name = candidate
                    break
            device = self._add_node("DEV", device_name, "Device")
            fc = self._add_node("FC", code, "FaultCode")
            self._add_edge(device, "HAS_FAULT", fc, evidence)

            root_text = self._extract_section(text, "根本原因")
            for line in re.split(r"[\n；;]", root_text):
                line = re.sub(r"^[\-\d\.\s①-⑩]+", "", line).strip()
                if len(line) < 6:
                    continue
                rc = self._add_node("RC", line, "RootCause")
                self._add_edge(fc, "ROOT_CAUSE", rc, evidence)

            repair_text = self._extract_section(text, "处理方案")
            for line in re.split(r"[\n；;]", repair_text):
                line = re.sub(r"^[\-\d\.\s①-⑩]+", "", line).strip()
                if len(line) < 6:
                    continue
                measure = self._add_node("MS", line, "Measure")
                self._add_edge(fc, "REPAIR", measure, evidence)
                for spare in SPARE_RE.findall(line.upper()):
                    sp = self._add_node("SP", spare, "Spare")
                    self._add_edge(measure, "REQUIRES", sp, evidence)

            if re.search(r"LOTO|停电|验电|放电|接地|挂牌", text):
                rule = self._add_node("SR", "电气安全红线十条：停电验电放电接地挂牌上锁", "SafetyRule",
                                      {"source": "制度文件/电气安全红线十条.md"})
                self._add_edge(fc, "GOVERNED_BY", rule, evidence)
        return {"nodes": len(self.nodes), "edges": len(self.edges)}

    # ------------------------------------------------------------------
    def query(self, fault_code: str | None = None, device: str | None = None) -> Dict[str, Any]:
        """按故障码/设备查询子图，返回根因、措施、备件与安全规程路径。"""
        matched = []
        for nid, node in self.nodes.items():
            if fault_code and node["label"] == "FaultCode" and node["name"].upper() == fault_code.upper():
                matched.append(nid)
            if device and node["label"] == "Device" and device in node["name"]:
                matched.append(nid)
        if not matched:
            return {"matched": [], "paths": [], "evidence": []}
        related_nodes = set(matched)
        paths, evidence = [], []
        for edge in self.edges:
            if edge["source"] in related_nodes or edge["target"] in related_nodes:
                if edge["source"] in related_nodes:
                    related_nodes.add(edge["target"])
                    s, t = self.nodes[edge["source"]]["name"], self.nodes[edge["target"]]["name"]
                    paths.append(f"{s} -[{edge['relation']}]-> {t}")
                evidence.append(edge["evidence"])
        # 二跳扩展（故障码 -> 措施 -> 备件）
        for edge in self.edges:
            if edge["source"] in related_nodes and edge["target"] not in related_nodes:
                related_nodes.add(edge["target"])
                s, t = self.nodes[edge["source"]]["name"], self.nodes[edge["target"]]["name"]
                paths.append(f"{s} -[{edge['relation']}]-> {t}")
        sub_nodes = [self.nodes[n] for n in related_nodes if n in self.nodes]
        return {
            "matched": [self.nodes[n]["name"] for n in matched],
            "paths": paths,
            "nodes": sub_nodes,
            "evidence": evidence[:10],
        }

    # ------------------------------------------------------------------
    def export_cypher(self) -> List[str]:
        """生成 Neo4j MERGE 导入语句（可重复执行，天然幂等）。"""
        statements = []
        for node in self.nodes.values():
            props = {"name": node["name"], **node["props"]}
            prop_str = ", ".join(f"{k}: '{str(v).replace(chr(39), chr(39)*2)}'" for k, v in props.items())
            statements.append(f"MERGE (n:{node['label']} {{id: '{node['id']}'}}) SET n += {{{prop_str}}};")
        for edge in self.edges:
            statements.append(
                f"MATCH (a {{id: '{edge['source']}'}}), (b {{id: '{edge['target']}'}}) "
                f"MERGE (a)-[r:{edge['relation']}]->(b) "
                f"SET r.source='{edge['evidence'].get('source','')}', "
                f"r.section='{edge['evidence'].get('section','')}';"
            )
        return statements

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"nodes": list(self.nodes.values()), "edges": self.edges},
                                         ensure_ascii=False, indent=2), encoding="utf-8")

    def save_cypher(self, path: str | Path) -> None:
        Path(path).write_text("\n".join(self.export_cypher()), encoding="utf-8")

    def stats(self) -> Dict[str, Any]:
        labels: Dict[str, int] = {}
        for node in self.nodes.values():
            labels[node["label"]] = labels.get(node["label"], 0) + 1
        return {"nodes": len(self.nodes), "edges": len(self.edges), "labels": labels}


class Neo4jBackend:
    """生产切换点：neo4j 驱动的同构封装（本交付未启动 Neo4j 服务）。"""

    def __init__(self, uri: str, user: str, password: str) -> None:
        from neo4j import GraphDatabase
        self.driver = GraphDatabase.driver(uri, auth=(user, password))

    def run_cypher(self, statements: List[str]) -> None:
        with self.driver.session() as session:
            for stmt in statements:
                session.run(stmt)
