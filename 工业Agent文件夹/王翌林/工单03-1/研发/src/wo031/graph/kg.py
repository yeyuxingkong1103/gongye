# -*- coding: utf-8 -*-
"""任务5：工业故障知识图谱（五元组）构建、校验与查询。

图谱模式
--------
设备 -包含-> 部件 -出现-> 故障码/故障现象 -对应-> 故障根因
故障根因 -维修措施-> 维修方案 -需要-> 备件
故障码 -必须遵守-> 安全规程；部件 -执行-> 点检标准

数据来源：50个故障案例库、变频器ERR04专题、备件安全库存表、设备台账示例、
日点检表、电气安全红线十条、电气图纸识别结果。所有节点/关系保留 evidence，
禁止凭空实体；构建后执行去重与关系校验。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

import networkx as nx

from ..common.config import CONFIG
from ..common.utils import json_write, read_jsonl
from .cypher import write_cypher_files
from .sources import (DEVICE_ID, SAFETY_ID, load_devices, load_drawing,
                      load_inspections, load_ledger_components, load_multimodal,
                      load_safety, load_spares, text_hash)

ALLOWED_REL = {"CONTAINS", "OCCURS_ON", "HAS_FAULT", "CAUSED_BY", "FIXED_BY",
               "REQUIRES_PART", "GOVERNED_BY", "CHECKED_BY", "HAS_DEVICE"}


class KnowledgeGraph:
    """工业故障知识图谱。"""

    def __init__(self) -> None:
        self.g = nx.MultiDiGraph()

    # ---------------- 节点/边 ----------------
    def add_node(self, node_id: str, label: str, **props) -> None:
        props.setdefault("label", label)
        if self.g.has_node(node_id):
            existing = self.g.nodes[node_id]
            for key, value in props.items():
                if key == "evidence" and existing.get("evidence") and value != existing["evidence"]:
                    evidences = existing["evidence"].split("；") if isinstance(existing["evidence"], str) else []
                    if value not in evidences:
                        existing["evidence"] = "；".join(evidences + [str(value)])
                elif key != "label" or not existing.get("label"):
                    existing[key] = value
            return
        self.g.add_node(node_id, **props)

    def add_edge(self, src: str, dst: str, rel: str, evidence: str, **props) -> None:
        if not self.g.has_node(src) or not self.g.has_node(dst):
            return  # 关系校验：禁止悬挂边
        if self.g.has_edge(src, dst, key=rel):
            data = self.g[src][dst][rel]
            evidences = str(data.get("evidence", "")).split("；")
            if evidence and evidence not in evidences:
                data["evidence"] = "；".join([e for e in evidences if e] + [evidence])
            return
        self.g.add_edge(src, dst, key=rel, rel=rel, evidence=evidence, **props)

    # ---------------- 构建 ----------------
    def build(self, items: Optional[List[Dict]] = None,
              multimodal: Optional[Dict] = None) -> Dict:
        self.g = nx.MultiDiGraph()
        items = items if items is not None else read_jsonl(CONFIG.INDEX_DIR / "knowledge_items.jsonl")
        multimodal = multimodal if multimodal is not None else load_multimodal()

        load_safety(self)
        load_devices(self)
        load_spares(self)
        load_inspections(self)
        for item in items:
            self._add_item(item)
        load_drawing(self, multimodal)
        load_ledger_components(self)
        summary = self.summary()
        json_write(CONFIG.GRAPH_DIR / "graph.json", nx.node_link_data(self.g, edges="links"))
        write_cypher_files(self.g, CONFIG.GRAPH_DIR)
        json_write(CONFIG.GRAPH_DIR / "graph_summary.json", summary)
        return summary

    def _add_item(self, item: Dict) -> None:
        source = item.get("source_document", "")
        section = item.get("source_section", "")
        evidence = f"{source} {section}".strip()
        device_type = item.get("device_type")
        if device_type:
            self.add_node(f"DEVTYPE:{device_type}", "DeviceType", name=device_type, evidence=evidence)
        components = [c.strip() for c in str(item.get("component_name") or "").split("、") if c.strip()]
        if item.get("component_id"):
            components.append(item["component_id"])
        components = list(dict.fromkeys(components))
        for comp in components:
            self.add_node(f"CMP:{comp}", "Component", name=comp,
                          system=item.get("system", ""), evidence=evidence)
            if device_type:
                self.add_edge(f"DEVTYPE:{device_type}", f"CMP:{comp}", "CONTAINS", evidence)
        if item.get("device_id"):
            self.add_node(f"DEV:{item['device_id']}", "Device", name=item.get("device_type", ""),
                          model=item.get("device_model", ""), evidence=evidence)
            for comp in components:
                self.add_edge(f"DEV:{item['device_id']}", f"CMP:{comp}", "CONTAINS", evidence)

        code = item.get("fault_code")
        if not code:
            return
        fault_id = f"FAULT:{code}"
        self.add_node(fault_id, "FaultCode", code=code, title=item.get("title", ""),
                      system=item.get("system", ""), source=source, evidence=evidence)
        self.add_edge(fault_id, SAFETY_ID, "GOVERNED_BY", evidence)
        for comp in components:
            self.add_edge(f"CMP:{comp}", fault_id, "OCCURS_ON", evidence)
        if device_type:
            self.add_edge(f"DEVTYPE:{device_type}", fault_id, "HAS_FAULT", evidence)
        if item.get("device_id"):
            self.add_edge(f"DEV:{item['device_id']}", fault_id, "HAS_FAULT", evidence)

        causes = [item.get("root_cause")] if item.get("root_cause") else []
        causes += [c for c in item.get("root_cause_candidates", []) if c and c not in causes]
        for idx, cause in enumerate(causes[:5]):
            clean = re.sub(r"\*\*|：.*$", "", str(cause)).strip()
            if len(clean) < 4:
                continue
            cause_id = f"CAUSE:{text_hash(clean)}"
            self.add_node(cause_id, "Cause", name=clean,
                          status="已确认" if idx == 0 and item.get("doc_type") == "topic" else "待检测确认",
                          evidence=evidence)
            self.add_edge(fault_id, cause_id, "CAUSED_BY", evidence)
            if item.get("repair_action"):
                measure = str(item["repair_action"]).strip()
                measure_id = f"MEAS:{text_hash(measure[:80])}"
                self.add_node(measure_id, "Measure", name=measure[:240], source=source, evidence=evidence)
                self.add_edge(cause_id, measure_id, "FIXED_BY", evidence)
                if item.get("spare_part_no"):
                    conf = (item.get("field_confidence") or {}).get("spare_part_no", 0.0)
                    spare_id = f"SPARE:{item['spare_part_no']}"
                    if not self.g.has_node(spare_id):
                        self.add_node(spare_id, "Spare", name=item["spare_part_no"],
                                      part_no=item["spare_part_no"], evidence=evidence,
                                      stock="待ERP校验")
                    self.add_edge(measure_id, spare_id, "REQUIRES_PART",
                                  evidence, evidence_type="explicit" if conf >= 0.75 else "inferred")

    # ---------------- 校验/统计 ----------------
    def summary(self) -> Dict:
        labels: Dict[str, int] = {}
        for _, data in self.g.nodes(data=True):
            labels[data.get("label", "?")] = labels.get(data.get("label", "?"), 0) + 1
        relations: Dict[str, int] = {}
        for _, _, data in self.g.edges(data=True):
            rel = data.get("rel", "?")
            relations[rel] = relations.get(rel, 0) + 1
        return {"nodes": self.g.number_of_nodes(), "edges": self.g.number_of_edges(),
                "node_labels": labels, "relations": relations,
                "fault_codes": sorted({d.get("code") for _, d in self.g.nodes(data=True)
                                       if d.get("label") == "FaultCode"})}

    def validate(self) -> Dict:
        """去重与关系校验：节点唯一、关系白名单、证据齐全、故障五元组覆盖。"""
        issues: List[str] = []
        for src, dst, data in self.g.edges(data=True):
            rel = data.get("rel", "")
            if rel not in ALLOWED_REL:
                issues.append(f"非法关系 {rel}: {src}->{dst}")
            if not data.get("evidence"):
                issues.append(f"关系缺证据 {src}-{rel}->{dst}")
        for node_id, data in self.g.nodes(data=True):
            if not (data.get("evidence") or data.get("source")):
                issues.append(f"实体缺来源 {node_id}")
        codes = sorted({d.get("code") for _, d in self.g.nodes(data=True) if d.get("label") == "FaultCode"})
        coverage = []
        for code in codes:
            facts = self.fault_facts(code)
            passed = bool(facts["causes"] and facts["measures"] and facts["spares"])
            coverage.append({"fault_code": code, "causes": len(facts["causes"]),
                             "measures": len(facts["measures"]), "spares": len(facts["spares"]),
                             "passed": passed})
        passed = sum(1 for c in coverage if c["passed"])
        report = {
            "nodes": self.g.number_of_nodes(), "edges": self.g.number_of_edges(),
            "fault_codes": len(codes), "five_tuple_passed": passed,
            "five_tuple_coverage": round(passed / max(1, len(codes)), 4),
            "duplicate_nodes": self.g.number_of_nodes() - len(set(self.g.nodes)),
            "issues": issues[:50], "issue_count": len(issues),
            "coverage_details": coverage,
        }
        json_write(CONFIG.GRAPH_DIR / "graph_validation.json", report)
        return report

    # ---------------- 查询 ----------------
    def fault_facts(self, code: str) -> Dict:
        code = (code or "").upper().replace("-", "").replace(" ", "")
        node = f"FAULT:{code}"
        empty = {"found": False, "fault_code": code, "devices": [], "components": [],
                 "causes": [], "measures": [], "spares": [], "safety": [], "paths": []}
        if not self.g.has_node(node):
            return empty
        facts = dict(empty, found=True, title=self.g.nodes[node].get("title"))
        for src, _, data in self.g.in_edges(node, data=True):
            rel = data.get("rel")
            if rel == "OCCURS_ON":
                facts["components"].append({"name": self.g.nodes[src].get("name"),
                                            "evidence": data.get("evidence")})
            elif rel == "HAS_FAULT":
                facts["devices"].append({"name": self.g.nodes[src].get("name"),
                                         "id": src.split(":", 1)[1], "evidence": data.get("evidence")})
        for _, dst, data in self.g.out_edges(node, data=True):
            rel = data.get("rel")
            if rel == "CAUSED_BY":
                name = self.g.nodes[dst].get("name", dst)
                facts["causes"].append({"name": name, "status": self.g.nodes[dst].get("status"),
                                        "evidence": data.get("evidence")})
                facts["paths"].append([code, "CAUSED_BY", name])
                for _, measure, mdata in self.g.out_edges(dst, data=True):
                    if mdata.get("rel") != "FIXED_BY":
                        continue
                    mname = self.g.nodes[measure].get("name", measure)
                    facts["measures"].append({"name": mname, "evidence": mdata.get("evidence")})
                    facts["paths"].append([code, "CAUSED_BY", name, "FIXED_BY", mname])
                    for _, spare, sdata in self.g.out_edges(measure, data=True):
                        if sdata.get("rel") == "REQUIRES_PART":
                            facts["spares"].append({
                                "part_no": spare.split(":", 1)[1],
                                "name": self.g.nodes[spare].get("name"),
                                "stock": self.g.nodes[spare].get("stock"),
                                "evidence": sdata.get("evidence"),
                                "evidence_type": sdata.get("evidence_type", "explicit"),
                            })
            elif rel == "GOVERNED_BY":
                facts["safety"].append({"name": self.g.nodes[dst].get("name"),
                                        "evidence": data.get("evidence")})
        for key, field in (("causes", "name"), ("measures", "name"),
                           ("spares", "part_no"), ("components", "name")):
            facts[key] = _dedupe(facts[key], field)
        return facts

    def component_faults(self, component: str) -> Dict:
        rows = []
        for node, data in self.g.nodes(data=True):
            if data.get("label") != "Component" or component not in str(data.get("name", "")):
                continue
            for _, fault, _, edata in self.g.out_edges(node, data=True, keys=True):
                if edata.get("rel") == "OCCURS_ON":
                    rows.append({"fault_code": fault.split(":", 1)[1],
                                 "title": self.g.nodes[fault].get("title"),
                                 "evidence": edata.get("evidence")})
        return {"component": component, "faults": _dedupe(rows, "fault_code")}

    def spare_usage(self, part_no: str) -> Dict:
        rows = []
        for node, data in self.g.nodes(data=True):
            if data.get("label") != "Spare":
                continue
            if part_no not in str(data.get("part_no", "")) and part_no not in str(data.get("name", "")):
                continue
            for src, _, edata in self.g.in_edges(node, data=True):
                if edata.get("rel") == "REQUIRES_PART":
                    rows.append({"measure": self.g.nodes[src].get("name"),
                                 "evidence": edata.get("evidence")})
        return {"part_no": part_no, "spare": self.g.nodes.get(f"SPARE:{part_no}", {}),
                "usages": rows}


def _dedupe(rows: List[Dict], key: str) -> List[Dict]:
    seen, out = set(), []
    for row in rows:
        value = row.get(key)
        if value in seen:
            continue
        seen.add(value)
        out.append(row)
    return out
