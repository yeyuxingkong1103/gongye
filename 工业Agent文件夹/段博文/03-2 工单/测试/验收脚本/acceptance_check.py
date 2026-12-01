# -*- coding: utf-8 -*-
"""验收脚本：核对 03-2 的目标指标与交付物是否齐备。

前置：`python run_eval.py` 已产出 data/output，且 `python run.py --port 8032` 已启动。
运行：python 验收脚本/acceptance_check.py
"""
import json
import sys
from pathlib import Path

import requests

CODE = Path(__file__).resolve().parents[2] / "研发" / "代码"
OUT = CODE / "data" / "output"
BASE = "http://127.0.0.1:8032"
RESULT = Path(__file__).resolve().parent / "验收结果.txt"
checks = []


def check(name: str, passed: bool, detail: str = "") -> None:
    """记录一条验收结论。"""
    checks.append((name, bool(passed), detail))


def load(name: str) -> dict:
    """读取输出 JSON。"""
    path = OUT / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main() -> int:
    """逐项验收并写结果文件。"""
    metrics = load("metrics.json")
    hit3 = load("hit3_compare.json")
    badcase = load("badcase.json")
    security = load("security_report.json")
    rewrite = load("rewrite_report.json")
    cache = load("cache_report.json")

    # 1. 产物完整性
    for name in ["metrics.json", "hit3_compare.json", "badcase.json", "rewrite_report.json",
                 "security_report.json", "cache_report.json", "baseline_details.jsonl",
                 "enhanced_details.jsonl"]:
        check(f"产物存在：{name}", (OUT / name).exists())

    # 2. 效果指标
    enhanced = (metrics.get("hit3") or {}).get("enhanced", 0)
    baseline = (metrics.get("hit3") or {}).get("baseline", 0)
    check("Hit@3 ≥ 91.7%", enhanced >= 91.7, f"增强 {enhanced}% / 基线 {baseline}%")
    check("Hit@3 优于基线", enhanced > baseline, f"+{round(enhanced - baseline, 2)}pt")
    token = (metrics.get("token") or {}).get("reduction_pct", 0)
    check("Token 成本下降 ≥ 15%", token >= 15, f"{token}%")
    rewrite_acc = (metrics.get("rewrite") or {}).get("accuracy", 0)
    check("改写准确率 ≥ 90%", rewrite_acc >= 90, f"{rewrite_acc}%")
    rewrite_p95 = ((metrics.get("rewrite") or {}).get("latency") or {}).get("p95", 999)
    check("改写 P95 < 250ms", rewrite_p95 < 250, f"{rewrite_p95}ms")
    check("注入拦截率 100%", (security.get("block_rate") or 0) >= 100,
          f"{security.get('attack_blocked')}/{security.get('attack_total')}")
    check("正常问句零误杀", (security.get("false_positive") or 0) == 0,
          f"误杀 {security.get('false_positive')} 条")
    check("缓存命中率 ≥ 30%", (cache.get("hit_rate") or 0) >= 30, f"{cache.get('hit_rate')}%")
    p95 = ((metrics.get("latency") or {}).get("enhanced") or {}).get("p95", 9999)
    check("检索 P95 < 800ms", p95 < 800, f"{p95}ms")
    fixed = (badcase.get("summary") or {}).get("fixed_count", 0)
    check("Badcase 对照 ≥ 20", fixed >= 20, f"已修复 {fixed} 条")

    # 3. 分题型覆盖
    types = (hit3.get("by_type_compare") or {})
    check("分题型覆盖 7 类", len(types) >= 7, "、".join(sorted(types)))
    check("Golden Set ≥ 100 题", (hit3.get("baseline") or {}).get("total", 0) >= 100,
          f"{(hit3.get('baseline') or {}).get('total')} 题")
    check("改写回归 ≥ 40 条", (rewrite.get("total") or 0) >= 40, f"{rewrite.get('total')} 条")

    # 4. 服务可用性
    try:
        health = requests.get(f"{BASE}/api/health", timeout=5).json()
        check("服务健康检查", health.get("status") == "ok", json.dumps(health, ensure_ascii=False))
        answer = requests.post(f"{BASE}/api/query",
                               json={"query": "轴承座温度八十多度，听诊有沙沙声"}, timeout=10).json()
        check("端到端问答返回引用", bool(answer.get("citations")), f"{len(answer.get('citations', []))} 条引用")
        check("答案含安全提示", "LOTO" in (answer.get("safety_notice") or ""),
              (answer.get("safety_notice") or "")[:40])
    except Exception as exc:  # noqa: BLE001 - 服务未启动也要给出结论
        check("服务健康检查", False, f"请求失败：{exc}")
        check("端到端问答返回引用", False, "服务未启动")
        check("答案含安全提示", False, "服务未启动")

    passed = sum(1 for _, ok, _ in checks if ok)
    lines = [f"03-2 验收结果：{passed}/{len(checks)} 通过", ""]
    lines += [f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}" for name, ok, detail in checks]
    RESULT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
