"""工单03-1 任务5：工业故障知识图谱 Neo4j MERGE Cypher 生成。

五元组：设备-故障-根因-措施-备件。所有节点/关系来自 entities.json（案例库原文），
备件只关联到案例原文中真实出现的备件名称/型号，不凭空造实体。
每个案例用独立 Cypher 变量名（d01/f01/...），避免同一语句内变量重复绑定；
节点用稳定 id 做 MERGE，重复导入幂等。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.config import REAL_KB

from paths import ARTIFACTS

DEVICE_IDS = {"电机": "DEV-01", "PLC": "DEV-02", "伺服": "DEV-03",
              "通讯": "DEV-04", "传感器": "DEV-05"}


def _esc(s: str) -> str:
    return str(s).replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ").replace("\r", " ")


def build_graph(entities_doc: dict | None = None) -> dict:
    """生成 MERGE Cypher，统计去重后的实体/关系数，写 wo03-1_graph.cypher。"""
    if entities_doc is None:
        entities_doc = json.loads((ARTIFACTS / "wo03-1_entities.json").read_text(encoding="utf-8"))

    header = [
        "// 工单03-1 工业设备故障知识图谱（五元组：设备-故障-根因-措施-备件）",
        "// 来源：故障库/50个故障案例库.md + 备件管理/备件安全库存表.md（全部 REAL_KB，无凭空实体）",
        "// 幂等：MERGE 按稳定 id 去重；evidence 属性保存来源证据，可反查案例号/备件序号。",
    ]
    lines: list[str] = []
    nodes: dict[tuple[str, str], str] = {}
    edges: dict[tuple[str, str, str], str] = {}

    def node(var: str, label: str, nid: str, props: dict):
        body = ", ".join(f"{k}:'{_esc(v)}'" for k, v in props.items())
        lines.append(f"MERGE ({var}:{label} {{{body}}})")
        nodes.setdefault((label, nid), nid)

    def edge(src_var: str, src_id: str, rel: str, dst_var: str, dst_id: str):
        edges.setdefault((src_id, rel, dst_id), rel)
        lines.append(f"MERGE ({src_var})-[:{rel}]->({dst_var})")

    for case in entities_doc["cases"]:
        no = case["case_no"]
        dv, fv, cv, xv = f"d{no}", f"f{no}", f"c{no}", f"x{no}"
        device, fault = case["device"], case["fault"]
        dev_id = DEVICE_IDS.get(device, "DEV-99")
        fid, cid, xid = f"FAULT-{no}", f"CAUSE-{no}", f"FIX-{no}"
        src = case["source"]

        node(dv, "Device", dev_id, {"id": dev_id, "name": device})
        node(fv, "Fault", fid, {"id": fid, "name": fault, "case_no": no, "evidence": src})
        edge(dv, dev_id, "HAS_FAULT", fv, fid)

        fields = case["metadata"]["five_sections"]
        if fields.get("根本原因"):
            node(cv, "Cause", cid, {"id": cid, "text": fields["根本原因"], "evidence": src})
            edge(fv, fid, "CAUSED_BY", cv, cid)
            if fields.get("处理方案"):
                node(xv, "Fix", xid, {"id": xid, "text": fields["处理方案"], "evidence": src})
                edge(cv, cid, "FIXED_BY", xv, xid)
                for k, ent in enumerate(e for e in case["entities"] if e["type"] == "备件"):
                    m = re.search(r"序号(\d+)", ent["evidence"])
                    sid = f"SP-{m.group(1)}" if m else "SP-" + str(abs(hash(ent["value"])) % 100000)
                    sv = f"s{no}_{k}"
                    node(sv, "SparePart", sid, {"id": sid, "name": ent["value"],
                                                "evidence": ent["evidence"]})
                    edge(xv, xid, "USES_SPARE", sv, sid)

    lines += [
        "// ---- 查询验证案例 ----",
        "// MATCH (d:Device {name:'电机'})-[:HAS_FAULT]->(f) RETURN f.name, f.case_no",
        "// MATCH (f:Fault {case_no:'04'})-[:CAUSED_BY]->(c)-[:FIXED_BY]->(x) RETURN c.text, x.text",
        "// MATCH (x:Fix)-[:USES_SPARE]->(s:SparePart) RETURN s.name, count(x) AS n ORDER BY n DESC LIMIT 10",
    ]
    cypher = "\n".join(header + lines) + "\n"
    (ARTIFACTS / "wo03-1_graph.cypher").write_text(cypher, encoding="utf-8")

    by_label: dict[str, int] = {}
    for label, _ in nodes:
        by_label[label] = by_label.get(label, 0) + 1
    by_relation: dict[str, int] = {}
    for rel in edges.values():
        by_relation[rel] = by_relation.get(rel, 0) + 1
    result = {
        "source": "wo03-1_entities.json (REAL_KB)",
        "data_status": REAL_KB,
        "five_tuple": "设备-故障-根因-措施-备件",
        "nodes": len(nodes),
        "edges": len(edges),
        "by_label": dict(sorted(by_label.items())),
        "by_relation": dict(sorted(by_relation.items())),
        "cypher_file": "data/artifacts/wo03-1_graph.cypher",
        "cypher_statements": sum(1 for ln in lines if ln.startswith("MERGE")),
        "dedup": "MERGE by id；去重后按 (起点id,关系,终点id) 统计，重复运行不产生重复节点/关系",
    }
    (ARTIFACTS / "wo03-1_graph_stats.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    print(build_graph())
