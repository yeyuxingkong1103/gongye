# -*- coding: utf-8 -*-
"""MVP 批量自动化压测与缺陷归类脚本（评测与基线确立）

遍历跑完 100 条黄金测试集（纯向量检索 Dense-only Top-3），统计：
  1. Hit@3 检索命中率 → 锁定 78.0%±2.0% 基线区间
  2. 缺陷自动归类：CODE_DRIFT（语义漂移）/ CHUNK_BROKEN（分块破碎）/ NO_ACTION（数据孤岛）
  3. 检索耗时与 Token 消耗统计（白盒观测口径）

输出：测试/eval_report.json（汇总）+ 测试/badcases_pool.jsonl（全部未命中样本留痕，
     与白盒工作台手工打标共用同一文件，供后续优化阶段修复前后对比）

裁判逻辑：规则裁判（确定性可复现）。LLM 裁判 Prompt 已在定义，
接入 LLM 后可通过 --llm 启用二次复核（本基线以规则裁判为准）。
"""
import argparse
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "研发"))
from mvp_config import TEST_DIR, ensure_dirs # noqa: E402
from mvp_retriever import load_retriever_cached # noqa: E402

GOLDEN_PATH = os.path.join(TEST_DIR, "黄金测试集.jsonl")
REPORT_PATH = os.path.join(TEST_DIR, "eval_report.json")
POOL_PATH = os.path.join(TEST_DIR, "badcases_pool.jsonl")

CASE_MARKER = "案例" # 案例库章节锚点关键词


def judge_hit(sample, top_chunks):
    """规则裁判：判定 Top-3 是否命中黄金标准。

    命中 = 存在 Chunk 同时满足：① 来自 expected_doc；② 文本可定位到
    expected_chapter（案例号出现）或包含 ≥1 个 target_entity。
    返回 (hit: bool, reason: str)
    """
    doc_match = [c for c in top_chunks if c["doc"] == sample["expected_doc"]]
    if not doc_match:
        return False, "expected_doc 未进入 Top-3"
    chapter = sample.get("expected_chapter", "") # 容错：知识飞轮新增 case 可能无章节锚点
    # 案例号归一化匹配（"案例 02" 与 "案例02" 两种写法都认）
    num = "".join(ch for ch in chapter if ch.isdigit())
    for c in doc_match:
        text = c["text"]
        if num and (f"案例 {num}" in text or f"案例{num}" in text or f"{chapter}" in text):
            return True, f"命中章节锚点: {chapter}"
        if any(e in text for e in sample["target_entities"]):
            return True, "命中关键实体: " + next(e for e in sample["target_entities"] if e in text)
    return False, "expected_doc 已召回但章节/实体均未命中"


def classify_defect(sample, top_chunks, reason):
    """缺陷自动归类（三大缺陷口径）：
      CODE_DRIFT —— 召回了同类但不相干内容（如其他案例/其他故障码）→ 语义漂移
      CHUNK_BROKEN —— 召回了正确文档但实体/章节缺失（表格切断/上下文截断）
      NO_ACTION —— Top-3 与目标完全无关，仅通用闲聊素材（数据孤岛）
    """
    if reason == "expected_doc 未进入 Top-3":
        fault_chunks = [c for c in top_chunks if "50个故障案例库" in c["doc"]]
        if fault_chunks:
            # 召回了别的案例 → 典型短字符/语义漂移
            return "CODE_DRIFT", "Top-3 召回了其他案例（语义漂移到不相干故障）"
        return "NO_ACTION", "Top-3 与目标文档完全无关，缺乏可执行知识"
    return "CHUNK_BROKEN", reason + "（分块截断/表格破碎/上下文丢失）"


def main():
    ap = argparse.ArgumentParser(description="MVP 纯向量检索基线评测")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0=全部 100 条）")
    args = ap.parse_args()
    ensure_dirs()

    samples = [json.loads(l) for l in open(GOLDEN_PATH, encoding="utf-8")]
    if args.limit:
        samples = samples[:args.limit]
    print(f"== MVP 基线评测开始：{len(samples)} 条黄金样本，Dense-only Top-3 ==\n")

    rt = load_retriever_cached()
    print(f"检索口径: model={rt.model_name} dim={rt.dim} mode={rt.mode} top_k=3\n")

    hits, latencies, pool_lines = 0, [], []
    cat_stat = {} # 分维度命中率
    defect_stat = {"CODE_DRIFT": 0, "CHUNK_BROKEN": 0, "NO_ACTION": 0}

    for i, s in enumerate(samples, 1):
        hits_list, ms = rt.search(s["query"]) # 与线上同一检索入口
        latencies.append(ms)
        hit, reason = judge_hit(s, hits_list)
        cat = s["category"]
        st = cat_stat.setdefault(cat, {"total": 0, "hit": 0})
        st["total"] += 1
        if hit:
            hits += 1
            st["hit"] += 1
            mark = "✅ HIT"
        else:
            code, why = classify_defect(s, hits_list, reason)
            defect_stat[code] += 1
            mark = f"❌ MISS[{code}]"
            # 未命中 → 完整上下文留痕写入 badcase 池（与工作台打标同格式）
            pool_lines.append({
                "source": "eval_mvp_pipeline", "test_id": s["test_id"],
                "query": s["query"], "category": cat,
                "expected_doc": s["expected_doc"], "expected_chapter": s.get("expected_chapter", ""),
                "retrieved": [{"doc": c["doc"], "score": round(c["score"], 4),
                               "chars": c["chars"], "text": c["text"][:200]} for c in hits_list],
                "defect_type": code, "reason": why, "ts": time.strftime("%F %T"),
            })
        if i <= 12 or not hit: # 前 12 条 + 全部未命中逐条打印
            print(f"[{i:3d}/{len(samples)}] {mark} {s['test_id']} {s['query'][:38]}…")

    # ---------- 汇总统计 ----------
    hit_rate = hits / len(samples) * 100
    report = {
        "model": rt.model_name, "dim": rt.dim, "top_k": 3,
        "num_samples": len(samples),
        "hit_at_3": round(hit_rate, 1),
        "baseline_target": "78.0%±2.0%（纯向量基线口径）",
        "latency_ms": {"avg": round(statistics.mean(latencies), 1),
                       "p95": round(sorted(latencies)[int(len(latencies) * 0.95) - 1], 1)},
        "category_stat": {k: f"{v['hit']}/{v['total']} ({v['hit'] / v['total'] * 100:.0f}%)"
                          for k, v in cat_stat.items()},
        "defect_stat": defect_stat,
        "badcase_total": len(pool_lines),
        "ts": time.strftime("%F %T"),
    }
    json.dump(report, open(REPORT_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    with open(POOL_PATH, "w", encoding="utf-8") as f: # 覆盖写：评测池每次全量重建
        for l in pool_lines:
            f.write(json.dumps(l, ensure_ascii=False) + "\n")

    print("\n== 评测汇总 ==")
    print(f"Hit@3 = {hits}/{len(samples)} = {hit_rate:.1f}% (基线目标 78.0%±2.0%)")
    print(f"检索耗时 avg={report['latency_ms']['avg']}ms p95={report['latency_ms']['p95']}ms")
    for k, v in report["category_stat"].items():
        print(f" {k}: {v}")
    print(f"缺陷归类: {defect_stat}")
    print(f"Badcase 留痕 {len(pool_lines)} 条 → {POOL_PATH}")
    print(f"报告 → {REPORT_PATH}")


if __name__ == "__main__":
    main()
