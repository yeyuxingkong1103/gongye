"""从故障案例库自动生成黄金测试集（Golden Test Set, ≥100条）。"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KB = ROOT / "data" / "knowledge" / "故障库" / "50个故障案例库.md"
OUT = ROOT / "data" / "golden_test_set.jsonl"

QUERY_TEMPLATES = [
    "{title}怎么修？需要什么备件？",
    "现场遇到{title}，应该怎么处理？",
    "设备{title}，帮我分析原因和排查步骤",
]

SAFETY_DEFAULT = "必须执行停电、验电、放电、挂牌上锁（LOTO）等适用安全规程"


def parse_cases(text: str) -> list[dict]:
    cases = []
    pattern = re.compile(r"### 案例\s*(\d+)｜([^\n]+)", re.M)
    matches = list(pattern.finditer(text))
    for i, m in enumerate(matches):
        body = text[m.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        cause = re.search(r"\*\*根本原因\*\*：([^\n]+)", body)
        solution = re.search(r"\*\*处理方案\*\*：([^\n]+)", body)
        safety = "LOTO" + ("；" + solution.group(1)[:60] if solution else "")
        cases.append({
            "case_no": m.group(1),
            "title": m.group(2).strip(),
            "cause": cause.group(1).strip() if cause else "",
            "solution": solution.group(1).strip() if solution else "",
            "safety": safety,
            "category": "电气故障",
        })
    return cases


def build() -> list[dict]:
    text = KB.read_text(encoding="utf-8")
    cases = parse_cases(text)
    records = []
    idx = 1
    for c in cases:
        for tpl in QUERY_TEMPLATES:
            records.append({
                "test_id": f"GOLDEN-{idx:03d}",
                "category": c["category"],
                "query": tpl.format(title=c["title"]),
                "query_metadata": {"device_type": "工业电气设备", "case_no": c["case_no"]},
                "ground_truth": {
                    "expected_doc": "故障库/50个故障案例库.md",
                    "expected_section": f"案例{c['case_no']}",
                    "key_entities": [c["title"]],
                    "root_cause": c["cause"],
                    "required_safety_step": SAFETY_DEFAULT,
                },
            })
            idx += 1
    # 补充短码类测试（占40%要求的短码覆盖）
    codes = ["ERR04", "ERR02", "ERR05", "KM1", "QF2", "SF/ERR", "OC", "F30001"]
    for i, code in enumerate(codes):
        for j in range(4):
            records.append({
                "test_id": f"GOLDEN-{idx:03d}",
                "category": "精确短码/元器件",
                "query": ["{}报警怎么处理？".format(code), "设备报{}，查什么？".format(code),
                          "{}红灯亮，故障原因是什么？".format(code), "现场{}故障，需要换什么备件？".format(code)][j],
                "query_metadata": {"device_type": "电气设备", "fault_code": code},
                "ground_truth": {
                    "expected_doc": "故障库",
                    "expected_section": "报警代码相关案例",
                    "key_entities": [code],
                    "required_safety_step": SAFETY_DEFAULT,
                },
            })
            idx += 1
    return records


if __name__ == "__main__":
    records = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
    print(f"生成 {len(records)} 条黄金测试集 -> {OUT}")
