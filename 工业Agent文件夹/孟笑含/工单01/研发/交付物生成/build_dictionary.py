# -*- coding: utf-8 -*-
"""生成交付物3：《工业黑话与规范术语映射词典 V1.0》(JSON)
输入：dictionary_data.py 的 RAW 语料表
输出：deliverables/03_黑话术语映射/工业黑话与规范术语映射词典V1.0.json
"""
import io
import json
import os
import sys

from dictionary_data import RAW

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from config import design_contracts, design_docs, runtime  # noqa: E402
OUT_DIR = design_docs()
os.makedirs(OUT_DIR, exist_ok=True)
OUT = os.path.join(OUT_DIR, "工业黑话与规范术语映射词典V1.0.json")

entries = []
for i, (coll, variants, std, code, comps, cases, note) in enumerate(RAW, start=1):
    entries.append({
        "id": "Jargon-%03d" % i,
        "colloquial": coll,
        "variants": variants,
        "standard_term": std,
        "fault_code": code,
        "components": [c.strip() for c in comps.split("/")],
        "case_refs": ["50个故障案例库.md#案例%02d" % c for c in cases],
        "note": note,
        "source": "50个故障案例库.md / 电气安全红线十条.md / 日点检表.md / 工单原文示范",
    })

doc = {
    "name": "工业黑话与规范术语映射词典",
    "version": "V1.0",
    "scope": "重工（矿山/冶金/港口）电气与自动化设备现场运维口述语料",
    "purpose": [
        "模块二「黑话转写」节点的改写词典",
        "知识图谱实体归一（口语 → 规范术语 → 领域实体）",
        "Agent Prompt 的术语约束词表",
        "新员工培训的对照手册（配合《新员工电气安全培训大纲》）",
    ],
    "usage": {
        "rewrite_rule": "命中 colloquial 或 variants 时，用 standard_term + fault_code 重写 query，"
                        "原文保留为 debug 字段（不得丢弃口语，便于回训与评估）",
        "disambiguation": "同一黑话对应多案例时，按 case_refs 顺序取 Top-K 由重排模型裁决",
        "safety_guard": "命中 note 中标注「违章」的条目时直接触发安全合规拦截，不得进入维修步骤生成",
        "eval": "词表命中率与改写准确率纳入回归测试集（≥200 条口语样本，人工标注金标准）",
    },
    "statistics": {
        "total": len(entries),
        "with_fault_code": sum(1 for e in entries if e["fault_code"] != "-"),
        "with_case_ref": sum(1 for e in entries if e["case_refs"]),
        "violation_entries": sum(1 for e in entries if "违章" in e["note"]),
    },
    "entries": entries,
}

with io.open(OUT, "w", encoding="utf-8") as fh:
    json.dump(doc, fh, ensure_ascii=False, indent=2)
print("dictionary ok: %d entries -> %s" % (len(entries), OUT))
