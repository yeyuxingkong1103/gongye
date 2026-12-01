# -*- coding: utf-8 -*-
"""交付物验收脚本：逐项核对 03-1 工单的硬性指标。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]           # 03-1 工单
CODE = ROOT / "研发" / "代码"
DATA = CODE / "data"
Q = DATA / "quality"


def load(name, default=None):
    """读取 JSON。"""
    path = Q / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else (default or {})


def main() -> int:
    """执行验收，打印 PASS/FAIL 清单并返回退出码。"""
    checks = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    inv = load("asset_inventory.json").get("statistics", {})
    run = load("run_summary.json")
    hit = load("hit3_compare.json").get("results", {})
    graph = load("quality_report.json").get("graph", {})
    quality = load("quality_report.json")
    review = load("review_queue.json", [])
    decisions = load("review_decisions.json", [])
    golden = load("golden_set.json", [])
    timing = load("parse_timing.json")
    redlines = 0
    items_path = Q / "knowledge_items.jsonl"
    if items_path.exists():
        for line in items_path.read_text(encoding="utf-8").splitlines():
            if line.strip() and '"item_id": "RL-' in line:
                redlines += 1

    check("资产 ≥17 份文档", inv.get("doc_count_excluding_images", 0) >= 17,
          f"{inv.get('doc_count_excluding_images')} 份")
    check("八大目录全覆盖", inv.get("category_coverage") == "8/8", inv.get("category_coverage"))
    check("解析零失败", run.get("parse", {}).get("failed_count") == 0,
          f"失败 {run.get('parse', {}).get('failed_count')}")
    check("故障案例 50 个", run.get("items", {}).get("by_type", {}).get("fault_case") == 50)
    check("点检规则 30 条", run.get("items", {}).get("by_type", {}).get("check_rule") == 30)
    check("备件 27 项", run.get("items", {}).get("by_type", {}).get("spare_part") == 27)
    check("安全红线 10 条", redlines == 10, f"{redlines} 条")
    check("Golden Set ≥100 题", len(golden) >= 100, f"{len(golden)} 题")
    check("三方案均有评测", set(hit) == {"fixed", "anchor", "parent_child"},
          ",".join(f"{k}:{v['hit_rate']}%" for k, v in hit.items()))
    check("锚点优于固定基线", hit.get("anchor", {}).get("hit_rate", 0) >
          hit.get("fixed", {}).get("hit_rate", 0))
    check("Parent-Child 优于固定基线", hit.get("parent_child", {}).get("hit_rate", 0) >
          hit.get("fixed", {}).get("hit_rate", 0))
    check("异步加速比 >1", (timing or {}).get("speedup", 0) > 1,
          f"{(timing or {}).get('speedup')}x")
    check("图谱 ≥250 节点", graph.get("node_count", 0) >= 250, f"{graph.get('node_count')} 节点")
    check("图谱 ≥300 关系", graph.get("edge_count", 0) >= 300, f"{graph.get('edge_count')} 关系")
    check("Cypher 导入脚本存在", (DATA / "graph" / "graph.cypher").exists())
    check("复核队列非空", len(review) > 0, f"{len(review)} 条")
    check("复核结论齐全", len(decisions) >= len(review))
    check("质量门禁全部通过", quality.get("passed") is True)
    check("向量幂等写入",
          quality.get("idempotent_write", {}).get("parent_child", {}).get("idempotent") is True)
    check("版本清单存在", (Q / "manifest.json").exists())

    print("=" * 64)
    print("工单 03-1 交付验收清单")
    print("=" * 64)
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))
    passed = sum(1 for _, ok, _ in checks if ok)
    print("-" * 64)
    print(f"合计：{passed}/{len(checks)} 项通过")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
