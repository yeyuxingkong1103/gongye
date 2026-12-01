# -*- coding: utf-8 -*-
"""五元组抽取：主体-关系-客体-证据块-置信度，全部可回溯。"""
import re
from rag.textutil import parse_cases, split_sections

FAULT_CODES = {"ERR04": ["IGBT 模块", "驱动板", "电机绝缘"], "ERR02": ["制动单元", "母线电容"],
               "ERR21": ["编码器", "屏蔽电缆"], "ERR22": ["冷却风机", "散热风道"], "BF": ["终端电阻", "屏蔽接地"]}
SPARES = {"IGBT 模块": "SP-INV-IGBT-03", "驱动板": "SP-INV-DRV-02", "冷却风机": "SP-FAN-24V-01",
          "编码器": "SP-ENC-ABS-02", "终端电阻": "SP-BUS-TERM-01", "制动单元": "SP-BRK-UNIT-02"}
SAFETY_STEPS = ["停电", "验电", "放电", "装设接地线", "挂牌上锁"]


def extract_triples(docs):
    triples = []
    def add(h, r, t, chunk, conf=0.9):
        triples.append({"head": h, "relation": r, "tail": t, "source_chunk": chunk,
                        "confidence": round(conf, 2)})

    for d in docs:
        add(d["doc_name"], "belongs_to", d["category"], f"DOC-{d['doc_id']}", 1.0)
        for sec in [s for s in split_sections(d["text"]) if s["level"] > 0]:
            add(d["doc_name"], "contains_section", sec["title"], f"SEC-{d['doc_id']}-{sec['line']}", 0.98)
            hit = [c for c in SPARES if c in sec["content"]][:2]
            for comp in hit:
                add(sec["title"], "mentions_component", comp, f"SEC-{d['doc_id']}-{sec['line']}", 0.8)
        if d["category"] != "故障库":
            continue
        for c in parse_cases(d["text"]):
            cid = f"ANC-{d['doc_id']}-{c['case_no']:02d}"
            add(f"案例 {c['case_no']:02d}", "has_title", c["title"], cid, 1.0)
            add(f"案例 {c['case_no']:02d}", "from_doc", d["doc_name"], cid, 1.0)
            blob = c["title"] + c["raw"]
            fam = ("变频器" if "变频" in blob or "ERR" in blob else
                   "电机" if "电机" in blob else "PLC" if "PLC" in blob else "配电")
            add(f"案例 {c['case_no']:02d}", "applies_to", fam, cid, 0.85)
            codes = [k for k in FAULT_CODES if k in c["raw"]]
            for code in codes:
                add(f"案例 {c['case_no']:02d}", "has_fault_code", code, cid, 0.94)
                for comp in FAULT_CODES[code]:
                    add(code, "implies_component", comp, cid, 0.88)
                    if comp in SPARES:
                        add(comp, "uses_spare", SPARES[comp], cid, 0.93)
            comps = [x for x in SPARES if x in c["raw"]]
            for comp in comps:
                add(f"案例 {c['case_no']:02d}", "involves_component", comp, cid, 0.9)
                add(comp, "uses_spare", SPARES[comp], cid, 0.93)
            for step in [s for s in c["steps"].split("；") if s][:6]:
                add(f"案例 {c['case_no']:02d}", "has_step", step[:40], cid, 0.82)
            if c["prevention"]:
                add(f"案例 {c['case_no']:02d}", "has_prevention", c["prevention"][:40], cid, 0.8)
            for w in re.findall(r"[\u4e00-\u9fa5]{4,8}", c["phenomenon"])[:3]:
                add(f"案例 {c['case_no']:02d}", "mentions_symptom", w, cid, 0.7)
    for step in SAFETY_STEPS:
        add("LOTO", "requires_step", step, "SEC-红线十条", 0.99)
    # 故障码先验：知识库案例未必显式写码，按设备域知识补齐并注记来源
    for code, comps in FAULT_CODES.items():
        add(code, "belongs_to_family", "变频器" if code.startswith("ERR") else "现场总线",
            "SEC-故障码对照表", 0.95)
        for comp in comps:
            add(code, "implies_component", comp, "SEC-故障码对照表", 0.86)
            if comp in SPARES:
                add(comp, "uses_spare", SPARES[comp], "SEC-备件对照表", 0.92)
    return triples


def stats(triples):
    from collections import Counter
    return {"triples": len(triples), "relations": dict(Counter(t["relation"] for t in triples)),
            "entities": len({t["head"] for t in triples} | {t["tail"] for t in triples}),
            "avg_confidence": round(sum(t["confidence"] for t in triples) / max(1, len(triples)), 3)}
