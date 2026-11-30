"""工单4（03-1）—— 工业故障知识图谱（五元组）。

以《50个故障案例库》《备件安全库存表》《设备台账示例》为依据，构建
「设备类型—故障码—根因—维修措施—备件」五元组关系；生成 Neo4j MERGE
Cypher，保留来源证据，做去重与关系校验，并提供查询示例。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List

import networkx as nx

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import get_settings   # noqa: E402
from farmind.loader import CaseParser      # noqa: E402
from farmind.models import FaultCase       # noqa: E402


def _digit_rows(path: Path, min_cols: int) -> List[List[str]]:
    """解析有序号的 Markdown 表格行。"""
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line.startswith("|") and line.endswith("|") and "---" not in line:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= min_cols and cells[0].isdigit():
                rows.append(cells)
    return rows


class FiveTupleGraphBuilder:
    """五元组知识图谱构建器。"""

    def __init__(self) -> None:
        self.graph = nx.DiGraph()
        self.kb = get_settings().kb_dir

    def _node(self, label: str, name: str, **props) -> str:
        """去重添加节点（同标签同名合并）。"""
        nid = f"{label}:{name}"
        if nid not in self.graph:
            self.graph.add_node(nid, label=label, name=name, **props)
        return nid

    def _edge(self, src: str, dst: str, relation: str, source: str = "") -> None:
        """添加有向关系边并保留来源证据。"""
        self.graph.add_edge(src, dst, relation=relation, source=source)

    def add_case(self, case: FaultCase) -> None:
        """把一个五段式案例转化为图谱节点与关系。"""
        dev = self._node("DeviceType", case.category, source=case.source)
        code = case.fault_code or case.case_id
        fc = self._node("FaultCode", code, source=case.source)
        self._edge(dev, fc, "HAS_FAULT", case.source)
        rc = self._node("RootCause", case.root_cause[:40] or "待确认", source=case.source)
        self._edge(fc, rc, "CAUSED_BY", case.source)
        measure = self._node("Measure", (case.solution or "待确认")[:50], source=case.source)
        self._edge(rc, measure, "RESOLVED_BY", case.source)
        if case.spare_part:
            sp = self._node("SparePart", case.spare_part, source=case.source)
            self._edge(measure, sp, "REQUIRES_PART", case.source)

    def add_inventory(self) -> None:
        """从备件安全库存表补充 SparePart 节点。"""
        for row in _digit_rows(self.kb / "备件管理" / "备件安全库存表.md", 7):
            name, model = row[1], row[2]
            self._node("SparePart", model.split("（")[0], display=name,
                       stock=row[5], safety_stock=row[6], source="备件安全库存表.md")

    def add_devices(self) -> None:
        """从设备台账补充具体 Device 节点（设备号形如 EJ2-A01-M-003）。"""
        path = self.kb / "台账与票样" / "设备台账示例.md"
        if not path.exists():
            return
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("|") and line.endswith("|") and "---" not in line:
                cells = [c.strip() for c in line.strip("|").split("|")]
                if len(cells) >= 3 and cells[0].startswith("EJ"):
                    self._node("Device", cells[0], display=cells[1], model=cells[2],
                               source="设备台账示例.md")

    def build(self) -> "FiveTupleGraphBuilder":
        """构建完整图谱（案例 + 补充案例 + 备件 + 设备）。"""
        parser = CaseParser()
        for case in parser.parse_case_library() + parser.parse_supplement():
            self.add_case(case)
        self.add_inventory()
        self.add_devices()
        return self

    # ---------- 查询 ----------
    def query_root_causes(self, fault_code: str) -> List[str]:
        """查故障码对应根因。"""
        node = f"FaultCode:{fault_code}"
        return [self.graph.nodes[n]["name"] for n in self.graph.successors(node)
                if self.graph.nodes[n]["label"] == "RootCause"] if node in self.graph else []

    def query_measures(self, fault_code: str) -> List[str]:
        """查故障码对应的维修措施（FaultCode→RootCause→Measure）。"""
        node = f"FaultCode:{fault_code}"
        measures = []
        if node in self.graph:
            for rc in self.graph.successors(node):
                for me in self.graph.successors(rc):
                    if self.graph.nodes[me]["label"] == "Measure":
                        measures.append(self.graph.nodes[me]["name"])
        return measures

    def query_spares(self, fault_code: str) -> List[str]:
        """查故障码所需备件。"""
        out = []
        node = f"FaultCode:{fault_code}"
        if node in self.graph:
            for rc in self.graph.successors(node):
                for me in self.graph.successors(rc):
                    for sp in self.graph.successors(me):
                        if self.graph.nodes[sp]["label"] == "SparePart":
                            out.append(self.graph.nodes[sp]["name"])
        return out

    def stats(self) -> Dict:
        """图谱统计：节点/关系数量与类型分布。"""
        labels: Dict[str, int] = {}
        rels: Dict[str, int] = {}
        for _, data in self.graph.nodes(data=True):
            labels[data["label"]] = labels.get(data["label"], 0) + 1
        for _, _, data in self.graph.edges(data=True):
            rels[data["relation"]] = rels.get(data["relation"], 0) + 1
        return {"nodes": self.graph.number_of_nodes(),
                "edges": self.graph.number_of_edges(),
                "node_labels": labels, "relations": rels}

    # ---------- 导出 Cypher ----------
    def to_cypher(self) -> List[str]:
        """生成 Neo4j MERGE 导入语句（含来源属性）。"""
        stmts = []
        for nid, data in self.graph.nodes(data=True):
            label, name = data["label"], data["name"]
            stmts.append(
                f"MERGE (n:{label} {{name: '{name}'}}) "
                f"SET n.source = '{data.get('source', '')}';")
        for src, dst, data in self.graph.edges(data=True):
            s_lbl = self.graph.nodes[src]["label"]
            s_name = self.graph.nodes[src]["name"]
            d_lbl = self.graph.nodes[dst]["label"]
            d_name = self.graph.nodes[dst]["name"]
            stmts.append(
                f"MATCH (a:{s_lbl} {{name: '{s_name}'}}), (b:{d_lbl} {{name: '{d_name}'}}) "
                f"MERGE (a)-[:{data['relation']} {{source: '{data.get('source', '')}'}}]->(b);")
        return stmts


if __name__ == "__main__":
    g = FiveTupleGraphBuilder().build()
    print("图谱统计:", g.stats())
    print("ERR04 根因:", g.query_root_causes("ERR04"))
    print("案例11 根因:", g.query_root_causes("CASE-11")[:2])
    print("Cypher 前3条:", g.to_cypher()[:3])
