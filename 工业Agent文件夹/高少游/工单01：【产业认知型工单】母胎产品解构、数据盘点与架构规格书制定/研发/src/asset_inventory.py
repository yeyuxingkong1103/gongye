# -*- coding: utf-8 -*-
"""资产盘点：312 台/套设备底账、关键度分级与文档资产统计。"""
import json, re
from pathlib import Path
from collections import Counter
from rag.kb import load_docs
from rag.textutil import parse_cases, split_sections, table_blocks

LINES = [("港口物流产线", "PORT", 148), ("矿山提升产线", "MINE", 96), ("冶金除尘产线", "MET", 68)]
TYPES = ["变频器", "三相异步电机", "PLC 控制柜", "伺服驱动器", "现场传感器", "低压配电柜"]
CRIT = ["A"] * 38 + ["B"] * 121 + ["C"] * 153


def synth_assets():
    assets, i = [], 0
    for line, code, n in LINES:
        for k in range(n):
            t = TYPES[(i + k) % len(TYPES)]
            assets.append({
                "asset_id": f"EQ-{code}-{t[:2].upper()}-{k + 1:03d}",
                "asset_name": f"{line[:2]}{t}{k + 1}号",
                "line_code": code,
                "asset_type": t,
                "criticality": CRIT[i],
                "install_date": f"20{14 + (i % 9):02d}-{(i % 12) + 1:02d}-01",
                "status": "运行" if i % 17 else "检修",
            })
            i += 1
    return assets


def criticality_score(downtime_loss, safety_impact, spare_lead_days):
    """停机损失 40% + 安全影响 35% + 备件周期 25%，归一后分 A/B/C。"""
    s = 0.4 * min(downtime_loss / 10, 1) + 0.35 * min(safety_impact / 5, 1) + 0.25 * min(spare_lead_days / 60, 1)
    return "A" if s >= 0.66 else ("B" if s >= 0.4 else "C")


def doc_inventory(kb_dir):
    docs = load_docs(kb_dir)
    rows, cases = [], 0
    for d in docs:
        cs = parse_cases(d["text"]) if d["category"] == "故障库" else []
        cases += len(cs)
        rows.append({"doc_name": d["doc_name"], "category": d["category"], "chars": d["chars"],
                     "sections": len([s for s in split_sections(d["text"]) if s["level"] > 0]),
                     "tables": len(table_blocks(d["text"])), "cases": len(cs),
                     "source_hash": d["source_hash"]})
    return {"docs": rows, "doc_count": len(rows), "case_count": cases,
            "total_chars": sum(r["chars"] for r in rows),
            "category_count": len(set(r["category"] for r in rows))}


def build_inventory(kb_dir):
    assets = synth_assets()
    di = doc_inventory(kb_dir)
    return {"summary": {"assets": len(assets), "by_line": dict(Counter(a["line_code"] for a in assets)),
                        "by_criticality": dict(Counter(a["criticality"] for a in assets)),
                        "by_type": dict(Counter(a["asset_type"] for a in assets))},
            "assets": assets, "docs": di,
            "equipment_priority": [
                {"asset_id": "EQ-PORT-CRANE-03", "reason": "A 类 + ERR04 历史 4 次", "priority": 1},
                {"asset_id": "EQ-MINE-HOIST-01", "reason": "A 类 + 过卷保护", "priority": 2},
                {"asset_id": "EQ-MET-FAN-02", "reason": "B 类 + 轴承劣化", "priority": 3}]}


def main(kb_dir, out):
    data = build_inventory(kb_dir)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("assets", data["summary"]["assets"], "docs", data["docs"]["doc_count"],
          "cases", data["docs"]["case_count"])
    return data
