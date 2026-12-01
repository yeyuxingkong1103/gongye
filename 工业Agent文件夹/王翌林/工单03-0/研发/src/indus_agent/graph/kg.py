# -*- coding: utf-8 -*-
"""任务5：工业故障知识图谱构建与查询。

图谱模式（五元组）：
  设备 --HAS_FAULT--> 故障码 --CAUSED_BY--> 根因 --FIXED_BY--> 维修措施
  维修措施 --REQUIRES_PART--> 备件；故障码 --GOVERNED_BY--> 安全规程
每条边保留 source/evidence 字段，禁止凭空实体。
本地使用 NetworkX 存储与查询，同时导出 Neo4j MERGE Cypher，可在真实 Neo4j
环境一键导入（本机未部署 Neo4j，导出文件即交付契约）。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

import networkx as nx

from ..common.config import CONFIG
from ..common.storage import json_write

SAFETY_ID = "SAFETY:LOTO"


def _nid(kind: str, key: str) -> str:
    return f"{kind}:{key}"


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


class KnowledgeGraph:
    """工业故障知识图谱。"""

    def __init__(self) -> None:
        self.g = nx.MultiDiGraph()

    # ---------------- 构建 ----------------
    def add_node(self, node_id: str, label: str, **props) -> None:
        if self.g.has_node(node_id):
            self.g.nodes[node_id].update(props)
            self.g.nodes[node_id]["label"] = label
        else:
            self.g.add_node(node_id, label=label, **props)

    def add_edge(self, src: str, dst: str, rel: str, **props) -> None:
        self.g.add_edge(src, dst, key=rel, rel=rel, **props)

    def build(self, items: List[Dict], erp_items: List[Dict], scada_points: Dict) -> Dict:
        self.g = nx.MultiDiGraph()
        # 备件节点
        for part in erp_items:
            self.add_node(_nid("SPARE", part["part_no"]), "Spare", name=part.get("name", ""),
                          local_stock=part.get("local_stock", 0), safety_stock=part.get("safety_stock", 0),
                          site="华东", stock_status=part.get("stock_status", "UNKNOWN"))
        # 设备节点
        device_id = scada_points.get("meta", {}).get("device_id", "EQ-PORT-CRANE-03")
        self.add_node(_nid("DEV", device_id), "Device",
                      name=scada_points.get("meta", {}).get("device_name", "港口门机主起升机构"),
                      site="华东基地")
        self.add_node(SAFETY_ID, "SafetyRule", name="LOTO 停送电与防坠落安全红线",
                      source="制度文件/电气安全红线十条.md")
        self.add_edge(_nid("DEV", device_id), SAFETY_ID, "GOVERNED_BY",
                      evidence="电气安全红线十条.md 第3条")

        fault_count = 0
        for it in items:
            if it.get("doc_type") not in {"fault_case", "topic"}:
                continue
            codes = it.get("fault_codes") or []
            if not codes:
                continue
            for code in codes:
                fault_id = _nid("FAULT", code)
                self.add_node(fault_id, "FaultCode", code=code, title=it["title"],
                              system=it.get("system", ""), source=it["source"])
                self.add_edge(fault_id, SAFETY_ID, "GOVERNED_BY",
                              evidence=f"{it['source']} {it['section']}")
                if it.get("doc_type") == "topic":
                    self.add_edge(_nid("DEV", device_id), fault_id, "HAS_FAULT",
                                  evidence=f"{it['source']} {it['section']}")
                # 根因（含候选）
                causes = [it.get("root_cause")] if it.get("root_cause") else []
                causes += [c for c in it.get("root_cause_candidates", []) if c and c not in causes]
                for idx, cause in enumerate(causes[:5]):
                    cause_clean = re.sub(r"\*\*|：.*$", "", str(cause)).strip()
                    if len(cause_clean) < 4:
                        continue
                    cid = _nid("CAUSE", _hash(cause_clean))
                    self.add_node(cid, "Cause", name=cause_clean,
                                  status="已确认" if idx == 0 and it.get("doc_type") == "topic" else "待检测确认")
                    self.add_edge(fault_id, cid, "CAUSED_BY",
                                  evidence=f"{it['source']} {it['section']}")
                    # 维修措施
                    if it.get("solution"):
                        sol = str(it["solution"]).strip()
                        mid = _nid("MEAS", _hash(sol[:80]))
                        self.add_node(mid, "Measure", name=sol[:200], source=it["source"])
                        self.add_edge(cid, mid, "FIXED_BY", evidence=it["section"])
                        for part_no in it.get("spares", []):
                            self.add_edge(mid, _nid("SPARE", part_no), "REQUIRES_PART",
                                          evidence=it["section"])
                # 元器件
                for comp in it.get("components", []):
                    self.add_edge(fault_id, _nid("CMP", comp), "OCCURS_ON",
                                  evidence=f"{it['source']} {it['section']}")
                    self.add_node(_nid("CMP", comp), "Component", name=comp)
                fault_count += 1

        summary = {
            "nodes": self.g.number_of_nodes(), "edges": self.g.number_of_edges(),
            "fault_codes": sorted({d["code"] for _, d in self.g.nodes(data=True)
                                   if d.get("label") == "FaultCode"}),
            "fault_count": fault_count,
            "node_labels": self._label_stats(),
        }
        return summary

    def _label_stats(self) -> Dict[str, int]:
        stats: Dict[str, int] = {}
        for _, d in self.g.nodes(data=True):
            stats[d.get("label", "?")] = stats.get(d.get("label", "?"), 0) + 1
        return stats

    # ---------------- 查询 ----------------
    def fault_facts(self, code: str) -> Dict:
        """按故障码查询：根因→措施→备件，附关系路径与证据。"""
        code = (code or "").upper().replace("-", "")
        node = _nid("FAULT", code)
        if not self.g.has_node(node):
            return {"found": False, "fault_code": code, "causes": [], "measures": [],
                    "spares": [], "safety": [], "paths": []}
        facts = {"found": True, "fault_code": code, "title": self.g.nodes[node].get("title"),
                 "causes": [], "measures": [], "spares": [], "safety": [], "paths": []}
        for _, cause, _, data in self.g.out_edges(node, data=True, keys=True):
            rel = data.get("rel")
            cname = self.g.nodes[cause].get("name", cause)
            if rel == "CAUSED_BY":
                facts["causes"].append({"name": cname, "status": self.g.nodes[cause].get("status"),
                                        "evidence": data.get("evidence")})
                facts["paths"].append([code, "CAUSED_BY", cname])
                for _, meas, _, d2 in self.g.out_edges(cause, data=True, keys=True):
                    if d2.get("rel") != "FIXED_BY":
                        continue
                    mname = self.g.nodes[meas].get("name", meas)
                    facts["measures"].append({"name": mname, "evidence": d2.get("evidence")})
                    facts["paths"].append([code, "CAUSED_BY", cname, "FIXED_BY", mname])
                    for _, spare, _, d3 in self.g.out_edges(meas, data=True, keys=True):
                        if d3.get("rel") == "REQUIRES_PART":
                            facts["spares"].append({
                                "part_no": spare.split(":", 1)[1],
                                "name": self.g.nodes[spare].get("name"),
                                "local_stock": self.g.nodes[spare].get("local_stock"),
                            })
            elif rel == "GOVERNED_BY":
                facts["safety"].append({"name": self.g.nodes[cause].get("name"),
                                        "evidence": data.get("evidence")})
        facts["causes"] = self._dedupe(facts["causes"], "name")
        facts["measures"] = self._dedupe(facts["measures"], "name")
        facts["spares"] = self._dedupe(facts["spares"], "part_no")
        return facts

    @staticmethod
    def _dedupe(rows: List[Dict], key: str) -> List[Dict]:
        seen, out = set(), []
        for r in rows:
            if r[key] not in seen:
                seen.add(r[key])
                out.append(r)
        return out

    def related_by_entity(self, entity: str) -> Dict:
        """按设备/元器件/备件实体查关联故障。"""
        out = {"entity": entity, "faults": []}
        for node, data in self.g.nodes(data=True):
            if data.get("label") not in {"Component", "Device"}:
                continue
            if entity not in str(data.get("name", "")) and entity not in node:
                continue
            for _, fault, _, ed in self.g.out_edges(node, data=True, keys=True):
                if ed.get("rel") in {"HAS_FAULT", "OCCURS_ON"}:
                    out["faults"].append({"fault_code": fault.split(":", 1)[1],
                                          "title": self.g.nodes[fault].get("title")})
        out["faults"] = self._dedupe(out["faults"], "fault_code")
        return out

    # ---------------- 导出 ----------------
    def to_cypher(self, path: Optional[Path] = None) -> str:
        lines = ["// 自动生成：Neo4j MERGE 导入语句（五元组）"]
        for node, d in self.g.nodes(data=True):
            label = d.get("label", "Entity")
            props = {k: v for k, v in d.items() if k != "label"}
            lines.append(f"MERGE (n:{label} {{id: '{node}'}}) SET n += {json.dumps(props, ensure_ascii=False)};")
        for src, dst, key, d in self.g.edges(keys=True, data=True):
            rel = re.sub(r"[^A-Z_]", "_", str(d.get("rel", key)).upper())
            props = {k: v for k, v in d.items() if k != "rel"}
            lines.append(f"MATCH (a {{id: '{src}'}}), (b {{id: '{dst}'}}) "
                         f"MERGE (a)-[:{rel} {json.dumps(props, ensure_ascii=False)}]->(b);")
        text = "\n".join(lines)
        out = Path(path or (CONFIG.GRAPH_DIR / "graph.cypher"))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        return text

    def save(self) -> Dict:
        data = nx.node_link_data(self.g, edges="links")
        json_write(CONFIG.GRAPH_DIR / "graph.json", data)
        self.to_cypher()
        return {"nodes": self.g.number_of_nodes(), "edges": self.g.number_of_edges()}

    def load(self) -> "KnowledgeGraph":
        data = json.loads((CONFIG.GRAPH_DIR / "graph.json").read_text(encoding="utf-8"))
        self.g = nx.node_link_graph(data, directed=True, multigraph=True, edges="links")
        return self

    def evaluate(self) -> Dict:
        """结构覆盖率：有根因的故障码必须能查到根因，有措施的必须能查到措施。"""
        codes = sorted({d["code"] for _, d in self.g.nodes(data=True) if d.get("label") == "FaultCode"})
        rows, ok = [], 0
        for code in codes:
            facts = self.fault_facts(code)
            has_cause = len(facts["causes"]) > 0
            has_measure = len(facts["measures"]) > 0
            passed = has_cause and has_measure
            ok += int(passed)
            rows.append({"fault_code": code, "causes": len(facts["causes"]),
                         "measures": len(facts["measures"]), "spares": len(facts["spares"]),
                         "passed": passed})
        acc = ok / max(1, len(codes))
        err04 = self.fault_facts("ERR04")
        return {"total_codes": len(codes), "passed": ok, "coverage": round(acc, 4),
                "target": 0.95, "passed_target": acc >= 0.95,
                "err04": {"causes": err04["causes"], "measures": err04["measures"][:2],
                          "spares": err04["spares"], "safety": err04["safety"]},
                "details": rows}
