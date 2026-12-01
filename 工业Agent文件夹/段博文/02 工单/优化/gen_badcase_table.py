# -*- coding: utf-8 -*-
"""
Badcase 明细表生成脚本
=====================
把 data/badcases_pool.jsonl 渲染为可读的 Markdown 表格与 CSV，供优化报告直接引用。
避免手工誊抄造成编号/根因不一致。

输出：
    优化/Badcase明细表.md
    优化/Badcase明细表.csv
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "研发" / "代码"))

from src.mvp_rag.config import SETTINGS  # noqa: E402

TYPE_CN = {"CODE_DRIFT": "语义漂移", "CHUNK_BROKEN": "分块破碎", "DATA_SILO": "数据孤岛"}


def main():
    recs = [json.loads(l) for l in open(SETTINGS.badcase_path, encoding="utf-8").read().splitlines() if l.strip()]
    out_dir = ROOT / "优化"
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for r in recs:
        top1 = (r.get("retrieved_chunks") or [{}])[0]
        rows.append({
            "编号": r.get("badcase_id", ""),
            "测试ID": r.get("test_id", "-"),
            "类别": r.get("category", "人工打标"),
            "提问": r.get("query", ""),
            "期望文档": r.get("expected_doc", "-"),
            "期望章节": r.get("expected_section", "-"),
            "Top-1 来源": "%s#%s" % (top1.get("source", "-"), top1.get("chunk_index", "-")),
            "Top-1 相似度": top1.get("score", "-"),
            "缺陷类型": TYPE_CN.get(r.get("defect_type"), r.get("defect_type", "")),
            "根因摘要": (r.get("root_cause") or r.get("note") or "")[:80],
        })

    # CSV
    csv_path = out_dir / "Badcase明细表.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    # Markdown：按缺陷类型分组
    manual_n = sum(1 for r in recs if r.get("marked_source") == "mvp_debugger")
    lines = ["# 工单02 Badcase 明细表", "",
             "> 来源：`data/badcases_pool.jsonl`（自动导出 %d 条 + 工作台人工打标 %d 条），共 %d 条。"
             % (len(rows) - manual_n, manual_n, len(rows)),
             "> 判定口径：Top-3 同时命中「文档 + 章节锚点 + 核心实体」才算通过，详见《黄金测试集与基线评测方案》。", ""]
    for code in ("CODE_DRIFT", "CHUNK_BROKEN", "DATA_SILO", "人工打标"):
        group = [r for r in rows if r["缺陷类型"] == TYPE_CN.get(code, code)]
        if not group:
            continue
        lines.append("## %s（%s，%d 条）" % (TYPE_CN.get(code, code), code, len(group)))
        lines.append("")
        lines.append("| 编号 | 提问（截断） | 期望章节 | Top-1 召回 | 相似度 | 根因 |")
        lines.append("|---|---|---|---|---|---|")
        for r in group:
            q = r["提问"].replace("|", "／")
            q = q if len(q) <= 34 else q[:34] + "…"
            sec = r["期望章节"].replace("|", "／")
            sec = sec if len(sec) <= 22 else sec[:22] + "…"
            root = r["根因摘要"].replace("|", "／")
            lines.append("| %s | %s | %s | %s | %s | %s |"
                         % (r["编号"], q, sec, r["Top-1 来源"], r["Top-1 相似度"], root))
        lines.append("")

    lines += ["---", "## 统计小结", "",
              "| 缺陷类型 | 条数 | 占比 |", "|---|---|---|"]
    for code in ("CODE_DRIFT", "CHUNK_BROKEN", "DATA_SILO"):
        n = sum(1 for r in rows if r["缺陷类型"] == TYPE_CN[code])
        lines.append("| %s（%s） | %d | %.0f%% |" % (TYPE_CN[code], code, n, n / len(rows) * 100))
    lines.append("| **合计** | **%d** | 100%% |" % len(rows))

    md_path = out_dir / "Badcase明细表.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print("[OK]", md_path)
    print("[OK]", csv_path)
    print("     共 %d 条，类型分布：%s" % (len(rows), {r["缺陷类型"] for r in rows}))


if __name__ == "__main__":
    main()
