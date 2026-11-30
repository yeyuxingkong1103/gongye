# -*- coding: utf-8 -*-
"""工业故障知识图谱构建（五元组 → Neo4j Cypher + 本地可执行图）

五元组：设备/部件 → 故障(码) → 根因 → 维修措施 → 备件，另挂安全规则（红线十条）。
双产物：
  1) neo4j_import.cypher —— MERGE 语句（幂等导入，实体/关系均带 source 证据）；
  2) kg_graph.json + 进程内 networkx 图 —— 无 Neo4j 环境时可本地执行同语义查询，
     图谱增强检索通过 query_by_faultcode() 调用（接口与 Cypher 查询一一对应）。
去重：实体名归一化（全半角/空格）+ MERGE 语义（已存在则合并，不重复建点）。
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import KB_ROOT
from kbp_parse import ENTITY_PAT
from kbp_chunk import DATA_DIR

CASE_PATH = os.path.join(KB_ROOT, "故障库", "50个故障案例库.md")
SPARE_PATH = os.path.join(KB_ROOT, "备件管理", "备件安全库存表.md")
RULE_PATH = os.path.join(KB_ROOT, "制度文件", "电气安全红线十条.md")
KG_JSON = os.path.join(DATA_DIR, "kg_graph.json")
CYPHER_PATH = os.path.join(DATA_DIR, "neo4j_import.cypher")

# 图谱关系类型常量（与设计文档中的图谱 Schema 一致）
REL = {"HAS_FAULT": "HAS_FAULT", "ROOT_CAUSE": "ROOT_CAUSE",
       "REPAIR": "REPAIR", "NEEDS_SPARE": "NEEDS_SPARE", "FOLLOWS_RULE": "FOLLOWS_RULE"}


def _norm(s):
    """实体名归一化：去空白/全角转半角，作为 MERGE 去重键"""
    return re.sub(r"\s+", "", (s or "")).replace("（", "(").replace("）", ")")


def _parse_cases():
    """解析 50 案例 → [{case_id, device, title, 现象, 根因, 处理方案, 备件, entities}]"""
    text = open(CASE_PATH, encoding="utf-8").read()
    cases, cur = [], None
    for ln in text.splitlines():
        m = re.match(r"^###\s+案例\s?(\d+)｜(.+)", ln) # 案例标题行
        if m:
            cur = {"case_id": f"CASE-{m.group(1).zfill(2)}", "title": m.group(2).strip(),
                   "现象": "", "排查步骤": "", "根本原因": "", "处理方案": "", "预防措施": ""}
            cases.append(cur)
            continue
        if cur: # 五段式字段逐行捕获
            fm = re.match(r"^-\s*\*\*(现象|排查步骤|根本原因|处理方案|预防措施)\*\*：(.*)", ln)
            if fm:
                cur[fm.group(1)] = fm.group(2).strip()
    for c in cases: # 推断设备类别（案例库一级分类）
        c["entities"] = sorted({e.replace(" ", "") for e in ENTITY_PAT.findall(
            " ".join([c["title"], c["现象"], c["根本原因"], c["处理方案"]]))})
        c["device"] = _guess_device(c)
    return cases


def _guess_device(case):
    """按案例标题/正文关键词归到设备大类（图谱设备节点）"""
    t = case["title"] + case["现象"]
    for key in ["变频器", "伺服", "PLC", "传感器", "编码器", "接触器", "断路器", "电机", "电源"]:
        if key in t:
            return key
    return "电机" if "电机" in case["title"] else "电气系统"


def _parse_spares():
    """解析备件安全库存表 → [{name, spec, stock, safety, lead_days}]"""
    spares = []
    for ln in open(SPARE_PATH, encoding="utf-8"):
        if not ln.strip().startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) >= 8 and cells[0].isdigit(): # 数据行：序号开头
            spares.append({"name": cells[1], "spec": cells[2], "stock": int(cells[5] or 0),
                           "safety": int(cells[6] or 0), "lead_days": cells[7]})
    return spares


def _parse_rules():
    """解析红线十条 → [{rule_id, text}]（安全规则节点；正文为表格：|序号|红线|依据|）"""
    rules = []
    for ln in open(RULE_PATH, encoding="utf-8"):
        if ln.strip().startswith("|"): # 表格行优先（本文件为表格式红线）
            cells = [c.strip().strip("*") for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0].isdigit():
                rules.append({"rule_id": f"RULE-{cells[0].zfill(2)}", "text": cells[1][:80]})
            continue
        m = re.match(r"^(\d+)[\.、]\s*(.+)", ln.strip()) # 兜底：普通编号行
        if m and len(m.group(2)) > 6:
            rules.append({"rule_id": f"RULE-{m.group(1).zfill(2)}", "text": m.group(2).strip()[:80]})
    return rules


def build_graph():
    """构建五元组图谱：networkx MultiDiGraph + 证据字段（每条边带 source 可溯源）"""
    import networkx as nx
    g = nx.MultiDiGraph()
    cases, spares, rules = _parse_cases(), _parse_spares(), _parse_rules()
    for r in rules: # ① 安全规则节点
        g.add_node(r["rule_id"], label="SafetyRule", name=r["text"])
    for s in spares: # ② 备件节点（带库存属性）
        key = "SP-" + _norm(s["name"])[:16]
        g.add_node(key, label="SparePart", name=s["name"], spec=s["spec"],
                   stock=s["stock"], safety_stock=s["safety"], lead_days=s["lead_days"])
    for c in cases: # ③ 案例 → 设备/故障/根因/措施/备件
        dev = "DEV-" + _norm(c["device"])[:12]
        g.add_node(dev, label="Device", name=c["device"]) # 设备节点
        fault = "FLT-" + c["case_id"][-2:] + "-" + _norm(c["title"])[:14]
        g.add_node(fault, label="Fault", name=c["title"], case_id=c["case_id"],
                   symptom=c["现象"], entities=c["entities"]) # 故障节点（含现象+实体）
        g.add_edge(dev, fault, key=REL["HAS_FAULT"], source=f"{c['case_id']}@50个故障案例库.md")
        root = "ROOT-" + _norm(c["根本原因"])[:20] or "ROOT-UNKNOWN"
        g.add_node(root, label="RootCause", name=c["根本原因"])
        g.add_edge(fault, root, key=REL["ROOT_CAUSE"], source=f"{c['case_id']}@根本原因")
        fix = "FIX-" + c["case_id"][-2:] + "-" + _norm(c["处理方案"])[:14]
        g.add_node(fix, label="RepairAction", name=c["处理方案"], steps=c["排查步骤"],
                   prevention=c["预防措施"])
        g.add_edge(root, fix, key=REL["REPAIR"], source=f"{c['case_id']}@处理方案")
        for e in c["entities"]: # 实体（故障码/编号）直连故障节点
            en = "ENT-" + e[:16]
            g.add_node(en, label="Entity", name=e)
            g.add_edge(en, fault, key=REL["HAS_FAULT"], source=f"{c['case_id']}@entities")
        matched = [s for s in spares if _norm(s["name"])[:6] and _norm(s["name"])[:6] in _norm(c["处理方案"] + c["title"])]
        for s in matched: # 处理方案中提到的备件连边
            sp = "SP-" + _norm(s["name"])[:16]
            g.add_edge(fix, sp, key=REL["NEEDS_SPARE"], source=f"{c['case_id']}@备件")
        for r in rules[:3]: # 维修措施默认挂前 3 条红线（LOTO 校验底座）
            g.add_edge(fix, r["rule_id"], key=REL["FOLLOWS_RULE"], source="电气安全红线十条.md")
    return g, {"cases": len(cases), "spares": len(spares), "rules": len(rules)}


def export_cypher(g):
    """导出 Neo4j MERGE 语句（幂等：重复执行不产生重复节点/边，边带 evidence）"""
    out = ["// 知识图谱导入脚本（MERGE 幂等，可重复执行）"]
    for n, d in g.nodes(data=True):
        label, name = d.get("label", "Entity"), d.get("name", n).replace('"', "'")
        props = f'd.id:"{n}", d.name:"{name}"'
        for k in ("case_id", "spec", "stock", "safety_stock"):
            if k in d:
                props += f', d.{k}:"{d[k]}"'
        out.append(f'MERGE (d:{label} {{{props}}});')
    for u, v, k, d in g.edges(keys=True, data=True):
        out.append(f'MATCH (a{{id:"{u}"}}),(b{{id:"{v}"}}) '
                   f'MERGE (a)-[r:{k}{{source:"{d.get("source","")}"}}]->(b);')
    return "\n".join(out)


def query_by_faultcode(g, code_or_text):
    """图谱查询：故障码/故障名 → 根因 → 维修措施 → 备件 + 安全规则（共用）"""
    hit_faults = []
    for n, d in g.nodes(data=True):
        if d.get("label") == "Fault":
            hay = json.dumps({k: str(d.get(k, "")) for k in ("name", "symptom", "case_id", "entities")}, ensure_ascii=False)
            if code_or_text.upper() in hay.upper(): # 大小写不敏感匹配故障码/关键词
                hit_faults.append(n)
    results = []
    for f in hit_faults[:5]: # 最多返回 5 条故障路径
        item = {"fault": f, "evidence": [], "root_causes": [], "repairs": [], "spares": [], "rules": []}
        for u, v, k, d in g.edges(f, keys=True, data=True):
            item["evidence"].append(d.get("source"))
            if k == REL["ROOT_CAUSE"]:
                item["root_causes"].append(g.nodes[v].get("name"))
            elif k == REL["FOLLOWS_RULE"]:
                pass
        for u, v, k, d in g.in_edges(f, keys=True, data=True): # 反向：实体→故障
            if k == REL["ROOT_CAUSE"] or u.startswith("ROOT"):
                item["root_causes"].append(g.nodes[u].get("name"))
        for r in g.successors(f): # 故障→根因→措施 两跳
            for r2 in g.successors(r):
                for r3 in g.successors(r2): # 措施→备件/规则
                    nd = g.nodes[r3]
                    (item["spares"] if nd.get("label") == "SparePart" else item["rules"]).append(
                        {"id": r3, "name": nd.get("name")})
        item["root_causes"] = list(dict.fromkeys(x for x in item["root_causes"] if x))
        item["repairs"] = list({g.nodes[r].get("name") for r in g.successors(f)
                                if g.nodes[r].get("label") == "RootCause"})
        results.append(item)
    return results


def main():
    g, stats = build_graph()
    os.makedirs(DATA_DIR, exist_ok=True)
    # ---- 产物 1：本地可执行图（节点/边全量 + 证据） ----
    nodes = [{"id": n, **{k: v for k, v in d.items()}} for n, d in g.nodes(data=True)]
    edges = [{"u": u, "v": v, "rel": k, "source": d.get("source", "")}
             for u, v, k, d in g.edges(keys=True, data=True)]
    with open(KG_JSON, "w", encoding="utf-8") as f:
        json.dump({"stats": stats, "n_nodes": len(nodes), "n_edges": len(edges),
                   "nodes": nodes, "edges": edges}, f, ensure_ascii=False, indent=1)
    # ---- 产物 2：Neo4j 导入脚本 ----
    with open(CYPHER_PATH, "w", encoding="utf-8") as f:
        f.write(export_cypher(g))
    print(f"[图谱] 节点 {len(nodes)} / 关系 {len(edges)} / 案例 {stats['cases']} / 备件 {stats['spares']}")
    # ---- 冒烟验证：故障码查询路径完整性 ----
    demo = query_by_faultcode(g, "轴承温度过高")
    print(f"[冒烟] '轴承温度过高' 命中 {len(demo)} 条故障路径；首条根因={demo[0]['root_causes'][:1] if demo else '无'}")
    print(f"[产物] {KG_JSON}\n[产物] {CYPHER_PATH}")


if __name__ == "__main__":
    main()
