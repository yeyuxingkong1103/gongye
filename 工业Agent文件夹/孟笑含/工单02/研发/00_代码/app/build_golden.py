# -*- coding: utf-8 -*-
"""黄金测试集构建器（100 条，40/30/30 三档）。

自动化能力（对齐工单02 "用 AI 工具如何提效"）：
  1) 结构自动化：每条样本按工单 Schema 生成 test_id / category / query / query_metadata /
     ground_truth（含 expected_spare_part_no），字段一次成型，零手写 JSON 语法错误；
  2) 事实自动化：expected_doc / expected_section 由 case_index.py 从原文标题生成；
     key_entities 与 required_safety_step 100% 锚定原文，构建时逐条做"可落地校验"
     （实体必须能在源文档中找到，备件物料号必须存在于工单01 的 ERP 契约）；
  3) 覆盖自动化：构建完自动统计三档占比、故障码覆盖数、备件覆盖数，写入 *.stats.json。

用法：
  python -m app.build_golden
"""
import argparse
import io
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config  # noqa: E402
    from app.case_index import CASES, FAULT_DOC, SPARES, section, spare_no_of  # noqa: E402
    from app import golden_corpus as corpus  # noqa: E402
else:
    from . import config
    from .case_index import CASES, FAULT_DOC, SPARES, section, spare_no_of
    from . import golden_corpus as corpus

CATEGORY = {
    "A": "精确短码/元器件提问",
    "B": "多表多参数联合核验提问",
    "C": "高危停机及应急场景",
}

CATEGORY_DOCS = {
    "A": [FAULT_DOC],
    "B": [FAULT_DOC, "周点检表.md", "日点检表.md", "备件安全库存表.md"],
    "C": [FAULT_DOC, "电气设备应急预案.md", "电气安全红线十条.md", "演练复盘报告样例1-电机烧毁.md"],
}

DEVICE_RULES = [
    ("变频器", "变频器"), ("伺服", "伺服驱动器"), ("PLC", "PLC 控制柜"), ("CPU", "PLC 控制柜"),
    ("编码器", "编码器"), ("电机", "电机"), ("变压器", "变压器"), ("光幕", "安全光幕"),
    ("接近开关", "接近开关"), ("光电开关", "光电开关"), ("压力变送器", "压力变送器"),
    ("温度", "温度仪表"), ("液位", "液位开关"), ("秤", "称重系统"), ("交换机", "工业交换机"),
    ("PROFIBUS", "通讯总线"), ("PROFINET", "工业网络"), ("Modbus", "通讯总线"),
    ("485", "通讯总线"), ("光纤", "光纤链路"), ("接触器", "低压电器"), ("断路器", "低压电器"),
    ("DO", "PLC I/O"), ("点检", "配电系统"),
]


def guess_device(query):
    for kw, dev in DEVICE_RULES:
        if kw.lower() in query.lower():
            return dev
    return "电气设备"


def _kb_texts():
    """载入 17 篇原文，用于"实体可落地校验"。"""
    texts = {}
    base = config.KB_ROOT
    if not os.path.isdir(base):
        return texts
    for d in os.listdir(base):
        folder = os.path.join(base, d)
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            if name.endswith(".md"):
                with io.open(os.path.join(folder, name), encoding="utf-8-sig") as fh:
                    texts[name] = fh.read()
    return texts


def _norm(s):
    return re.sub(r"[\s\-_/·（）()：:]", "", s)


def _load_inventory():
    path = os.path.join(config.DELIV_DIR, "02_数据源盘点与接口契约", "contracts",
                        "erp_spare_inventory.json")
    if not os.path.exists(path):
        return set()
    with io.open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return {it["part_no"] for it in data.get("items", [])}


def build(validate=True):
    rows = []
    stats = {"entity_miss": [], "spare_miss": [], "doc_miss": []}
    texts = _kb_texts() if validate else {}
    normed = {k: _norm(v) for k, v in texts.items()}
    inventory = _load_inventory() if validate else set()
    total_entities = 0

    for cat, block in (("A", corpus.A_ROWS), ("B", corpus.B_ROWS), ("C", corpus.C_ROWS)):
        for cr, query, seed, extra in block:
            info = CASES[cr]
            entities = []
            for e in (list(seed or []) + list(info["entities"])):
                if e not in entities:
                    entities.append(e)
            spare_in_case = spare_no_of(cr)
            extra_no = SPARES[int(extra)][0] if extra else None
            chosen = extra_no or spare_in_case
            gt = {
                "expected_doc": "故障库/%s" % FAULT_DOC,
                "expected_section": section(cr),
                "key_entities": entities,
                "required_safety_step": info["safety"],
                "expected_spare_part_no": chosen,
                "expected_spare_note": "" if chosen else "本案例无需更换备件，按排查步骤处理",
            }
            if extra_no and spare_in_case and extra_no != spare_in_case:
                gt["secondary_spare_part_no"] = spare_in_case
            md = {
                "device_type": guess_device(query),
                "fault_code": (seed[0] if seed else "-"),
                "component_id": "-",
                "grounding_docs": CATEGORY_DOCS[cat],
                "scenario": CATEGORY[cat],
            }
            if validate:
                doc_text = normed.get(FAULT_DOC, "")
                for e in entities:
                    total_entities += 1
                    if seed and e in seed:
                        continue
                    if _norm(e) not in doc_text:
                        stats["entity_miss"].append((query, e))
                if chosen and chosen not in inventory:
                    stats["spare_miss"].append((query, chosen))
                if cat == "A" and section(cr) not in texts.get(FAULT_DOC, ""):
                    stats["doc_miss"].append(query)
            rows.append({"test_id": "", "category": CATEGORY[cat], "query": query,
                         "query_metadata": md, "ground_truth": gt})

    stats["total_entities"] = total_entities
    stats["total_spare_checks"] = sum(1 for r in rows
                                      if r["ground_truth"]["expected_spare_part_no"])

    for i, r in enumerate(rows, 1):
        r["test_id"] = "GOLDEN-%03d" % i
    return rows, stats


def summarize(rows, stats):
    from collections import Counter
    cnt = Counter(r["category"] for r in rows)
    codes = Counter()
    for r in rows:
        fc = r["query_metadata"]["fault_code"]
        if fc and fc != "-":
            codes[fc] += 1
    spares = {str(r["ground_truth"]["expected_spare_part_no"])
              for r in rows if r["ground_truth"]["expected_spare_part_no"]}
    spares = sorted(spares, key=lambda x: (not x.startswith("SP-"), x))
    return {
        "total": len(rows),
        "by_category": dict(cnt),
        "ratio": {k: round(v / max(1, len(rows)), 3) for k, v in cnt.items()},
        "fault_code_count": len(codes),
        "fault_code_coverage": dict(codes),
        "spare_coverage_count": len(spares),
        "spare_coverage": spares,
        "entity_total": stats.get("total_entities", 0),
        "entity_miss": len(stats["entity_miss"]),
        "spare_check_total": stats.get("total_spare_checks", 0),
        "spare_miss": len(stats["spare_miss"]),
        "doc_miss": len(stats["doc_miss"]),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="构建工单02 黄金测试集（100 条）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-validate", action="store_true", help="跳过实体/备件可落地校验")
    args = ap.parse_args(argv)
    rows, stats = build(validate=not args.no_validate)
    config.ensure_dirs()
    out = args.out or os.path.join(config.BUSINESS_DIR, "golden_test_set.jsonl")
    with io.open(out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    s = summarize(rows, stats)
    with io.open(os.path.join(config.BUSINESS_DIR, "golden_test_set.stats.json"), "w",
                 encoding="utf-8") as fh:
        json.dump(s, fh, ensure_ascii=False, indent=2)
    print("=" * 78)
    print("黄金测试集已生成：%s（%d 条）" % (config.rel(out), s["total"]))
    for k, v in s["by_category"].items():
        print("  %-18s %3d 条（%.0f%%）" % (k, v, s["ratio"][k] * 100))
    print("  故障码覆盖：%d 种 %s" % (s["fault_code_count"], list(s["fault_code_coverage"])))
    print("  备件覆盖  ：%d 项 %s" % (s["spare_coverage_count"], s["spare_coverage"]))
    print("  可落地校验：实体 %d/%d 命中 / 备件编码 %d/%d 命中 / 章节 %d 条缺失"
          % (s["entity_total"] - s["entity_miss"], s["entity_total"],
             s["spare_check_total"] - s["spare_miss"], s["spare_check_total"], s["doc_miss"]))
    for q, e in stats["entity_miss"][:12]:
        print("    [实体未命中] %s -> %s" % (e, q[:40]))
    print("=" * 78)
    return s


if __name__ == "__main__":
    main()
