# -*- coding: utf-8 -*-
"""Neo4j 知识图谱增强：五元组事实推理 + 与向量检索结果加权融合。

图谱模式（来自 03-1）：设备 -包含-> 部件 -出现-> 故障码 -对应-> 根因
根因 -维修措施-> 方案 -需要-> 备件；故障码 -必须遵守-> 安全规程。
本机无 Neo4j 时直接复用 NetworkX 图谱快照（同 schema），并支持导出 Cypher。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

import networkx as nx

from ..common.config import CONFIG
from ..common.utils import json_read

STOPWORDS = {"故障", "异常", "检查", "确认", "更换", "处理", "模块", "或者", "以及", "进行"}


def _phrases(text: str) -> List[str]:
    """把根因/措施长句切成可匹配的短语（>=4 字，去停用词）。"""
    parts = re.split(r"[，。；、\n\r\-—/：:（）()]+", str(text))
    result = []
    for part in parts:
        part = re.sub(r"^\d+[\.\s]*", "", part.strip())
        part = part.replace("**", "")
        if len(part) >= 4 and part not in STOPWORDS:
            result.append(part[:24])
    return result


class GraphEnhancer:
    """加载图谱快照，提供故障五元组推理与检索加权。"""

    def __init__(self, graph_path=None) -> None:
        path = graph_path or CONFIG.GRAPH_FILE
        data = json_read(path, default={"nodes": [], "links": []})
        graph = nx.MultiDiGraph()
        for node in data.get("nodes", []):
            graph.add_node(node["id"], **{k: v for k, v in node.items() if k != "id"})
        for link in data.get("links", []):
            graph.add_edge(link["source"], link["target"],
                           key=link.get("key", link.get("rel")), **{
                               k: v for k, v in link.items()
                               if k not in {"source", "target", "key"}})
        self.graph = graph
        self.backend = "networkx-snapshot（Neo4j 同 schema，可执行 data/graph/*.cypher 导入）"

    # ---------------- 实体定位 ----------------
    def locate_faults(self, entities: Dict) -> List[str]:
        faults: List[str] = []
        for code in entities.get("fault_codes", []):
            node = f"FAULT:{str(code).upper()}"
            if self.graph.has_node(node):
                faults.append(node)
        components = [c.upper() for c in entities.get("components", [])]
        if not faults and components:
            # 部件名可能带后缀（如“IGBT 模块”），用包含关系做宽松匹配
            comp_nodes = [cid for cid, cdata in self.graph.nodes(data=True)
                          if cdata.get("label") == "Component"]
            for node, data in self.graph.nodes(data=True):
                if data.get("label") != "FaultCode":
                    continue
                for comp_node in comp_nodes:
                    cname = (self.graph.nodes[comp_node].get("name")
                             or comp_node.split(":", 1)[-1]).upper()
                    if any(comp in cname or cname in comp for comp in components) \
                            and self.graph.has_edge(comp_node, node):
                        faults.append(node)
                        break
        return list(dict.fromkeys(faults))

    # ---------------- 五元组 ----------------
    def fault_facts(self, fault_node: str) -> Dict:
        g = self.graph
        facts = {"fault_code": fault_node.split(":", 1)[-1], "title": g.nodes[fault_node].get("title", ""),
                 "causes": [], "measures": [], "spares": [], "safety": [], "paths": []}
        # 图谱 schema：FAULT -CAUSED_BY-> CAUSE -FIXED_BY-> MEAS -REQUIRES_PART-> SPARE
        for _, cause, data in g.out_edges(fault_node, data=True):
            if data.get("rel") == "CAUSED_BY":
                cause_name = g.nodes[cause].get("name", "")
                facts["causes"].append({"name": cause_name, "evidence": data.get("evidence", "")})
                for _, measure, mdata in g.out_edges(cause, data=True):
                    if mdata.get("rel") != "FIXED_BY":
                        continue
                    measure_name = g.nodes[measure].get("name", "")
                    facts["measures"].append({"name": measure_name,
                                              "evidence": mdata.get("evidence", "")})
                    facts["paths"].append([facts["fault_code"], "CAUSED_BY", cause_name[:40],
                                           "FIXED_BY", measure_name[:40]])
                    for _, spare, sdata in g.out_edges(measure, data=True):
                        if sdata.get("rel") == "REQUIRES_PART":
                            facts["spares"].append({"part_no": g.nodes[spare].get("part_no", ""),
                                                    "name": g.nodes[spare].get("name", ""),
                                                    "evidence": sdata.get("evidence", "")})
        for _, dst, data in g.out_edges(fault_node, data=True):
            if data.get("rel") == "GOVERNED_BY":
                facts["safety"].append({"name": g.nodes[dst].get("name", ""),
                                        "evidence": data.get("evidence", "")})
        # 去重
        for key in ("causes", "measures", "spares", "safety"):
            unique = {f"{item.get('name') or item.get('part_no')}": item for item in facts[key]}
            facts[key] = list(unique.values())
        return facts

    def facts_for_query(self, entities: Dict, max_facts: int = 6) -> Dict:
        fault_nodes = self.locate_faults(entities)
        if not fault_nodes:
            return {"found": False, "faults": [], "facts": []}
        all_facts = [self.fault_facts(node) for node in fault_nodes[:max_facts]]
        return {"found": True, "faults": [n.split(":", 1)[-1] for n in fault_nodes],
                "facts": all_facts,
                "backend": self.backend}

    # ---------------- 融合 ----------------
    def boost(self, hits: List[Dict], entities: Dict, weight: float = 0.15,
              max_facts: int = 6) -> Dict:
        """按"图谱证据词与切片文本重合度"加分，保持可解释来源。"""
        facts_pack = self.facts_for_query(entities, max_facts)
        if not facts_pack.get("found"):
            return {"hits": hits, "facts": facts_pack, "applied": False}
        terms: List[str] = []
        safety_terms: List[str] = []
        for facts in facts_pack["facts"]:
            for cause in facts["causes"]:
                terms.extend(_phrases(cause["name"]))
            for measure in facts["measures"]:
                terms.extend(_phrases(measure["name"]))
            for spare in facts["spares"]:
                terms.append(spare["part_no"])
            for rule in facts["safety"]:
                safety_terms.extend(["LOTO", "停电", "验电", "挂牌上锁", "放电"])
        terms = [t for t in dict.fromkeys(terms) if t]
        codes = [str(c).upper() for c in entities.get("fault_codes", [])]
        boosted: List[Dict] = []
        for hit in hits:
            text = (hit.get("text", "") + " " + str(hit.get("section", ""))).upper()
            matched = [term for term in terms if term.upper() in text]
            safety_hit = [term for term in safety_terms if term in text]
            bonus = min(0.03, 0.004 * len(matched) * (weight / 0.15 if weight else 0)) \
                + (0.006 * len(safety_hit) * (weight / 0.15 if weight else 0))
            if codes and any(code in text for code in codes):
                bonus += 0.01 * (weight / 0.15 if weight else 0)
            item = dict(hit)
            item["graph_bonus"] = round(bonus, 6)
            item["graph_terms"] = matched[:6]
            item["graph_codes"] = [c for c in codes if c in text]
            base = float(hit.get("rerank_score", hit.get("rrf_score", 0.0)))
            item["final_score"] = round(base + bonus, 6)
            boosted.append(item)
        boosted.sort(key=lambda h: -h["final_score"])
        for rank, hit in enumerate(boosted, start=1):
            hit["graph_rank"] = rank
        return {"hits": boosted, "facts": facts_pack, "applied": True,
                "graph_weight": weight, "matched_terms": len(terms),
                "safety_terms": safety_terms[:6]}
