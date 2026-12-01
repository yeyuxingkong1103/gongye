# -*- coding: utf-8 -*-
"""全链路验收自检（工单02 两项核心验收指标的自动化判定）。

验收 1｜链路连通性（PoC 达标）
    · 建库产物齐全（manifest / chunks / 向量库 / 切块日志）
    · 索引结构合规（HNSW + COSINE + 1024 维 + chunk_size=500/overlap=50）
    · 业务测试场景可直接问答（"汇川变频器跳红灯报04…"），端到端 ≤ 8s，并输出自然语言建议
验收 2｜检索准确率基线（量化底线）
    · Golden Test Set 100 条，40/30/30 三档；Hit@3 落在 78.0%±2.0%，硬性失败率约 22%
验收 3｜Badcase 抓包 ≥ 20 条且三类缺陷齐全（含完整上下文与日志）
验收 4｜白盒观测字段齐全（相似度 / 字符长度 / 耗时 / Token）

用法：
  python validate_mvp.py            # 全部检查（含重新评测）
  python validate_mvp.py --quick    # 复用已有 eval_summary.json
"""
import argparse
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app import config  # noqa: E402

ok = True
report = []


def check(cond, msg):
    global ok
    report.append(("PASS" if cond else "FAIL") + " | " + msg)
    if not cond:
        ok = False


def info(msg):
    report.append("INFO | " + msg)


def check_build_artifacts():
    for p in (config.INGEST_MANIFEST, config.ARTIFACTS_CHUNKS,
              config.ARTIFACTS_EMB, config.ARTIFACTS_INDEX, config.CHUNK_LOG):
        check(os.path.exists(p), "建库产物存在: %s" % config.rel(p))
    if not os.path.exists(config.INGEST_MANIFEST):
        return
    with io.open(config.INGEST_MANIFEST, encoding="utf-8") as fh:
        m = json.load(fh)
    check(m.get("num_docs") == 17, "源资产挂载 17 篇（实际 %s）" % m.get("num_docs"))
    check(len(m.get("dirs", [])) == 8, "覆盖 8 大目录（实际 %s）" % len(m.get("dirs", [])))
    check(all(d.get("sha1") for d in m.get("docs", [])), "每篇文档均有 sha1 指纹（可追溯）")


def check_index():
    from app.ingest import load_collection_meta
    meta = load_collection_meta()
    check(bool(meta), "向量库元信息可读")
    if not meta:
        return meta
    check(meta.get("index_type") == "HNSW", "索引类型 HNSW（实际 %s）" % meta.get("index_type"))
    check(meta.get("metric_type") == "COSINE", "距离度量 COSINE（实际 %s）" % meta.get("metric_type"))
    check(meta.get("dim") == 1024, "向量维度 1024（实际 %s）" % meta.get("dim"))
    check(meta.get("chunk_size") == 500 and meta.get("chunk_overlap") == 50,
          "切块参数 chunk_size=500 / overlap=50（实际 %s/%s）"
          % (meta.get("chunk_size"), meta.get("chunk_overlap")))
    check(meta.get("num_entities", 0) > 100, "集合实体数 %s（>100）" % meta.get("num_entities"))
    check(meta.get("num_edges", 0) > 0, "HNSW 图边数 %s（已建图）" % meta.get("num_edges"))
    info("Embedding 后端：%s" % (meta.get("embedding") or {}).get("backend"))
    info("HNSW：M=%s efC=%s efS=%s / 实体 %s / 边 %s"
         % (meta.get("hnsw_m"), meta.get("hnsw_ef_construction"), meta.get("hnsw_ef_search"),
            meta.get("num_entities"), meta.get("num_edges")))
    return meta


def check_business_scenario():
    """验收 1：业务测试场景端到端跑通 + 8 秒时延。"""
    from app.rag import MVPQAPipeline
    q = "汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因，应该怎么处理？"
    pipe = MVPQAPipeline()
    t0 = time.perf_counter()
    rec = pipe.ask(q, persist=True, source="acceptance")
    elapsed = (time.perf_counter() - t0) * 1000
    check(rec["top_k"] == 3, "返回 Top-3 召回（实际 %s）" % rec["top_k"])
    check(len(rec["answer"]) > 80, "输出自然语言排查建议（%d 字）" % len(rec["answer"]))
    check(elapsed <= 8000, "端到端时延 %.1fms <= 8000ms" % elapsed)
    ch = rec["retrieved"][0]
    for f in ("source_doc", "cosine_similarity", "char_len", "content"):
        check(f in ch and ch[f] not in (None, ""), "Top-1 卡片含白盒字段 %s" % f)
    check(rec["token_total"] > 0, "Token 消耗已统计（%d）" % rec["token_total"])
    check("背景知识" in rec["prompt"] and "用户问题" in rec["prompt"], "使用基线 Prompt 模板")
    check("安全" not in config.BASELINE_PROMPT, "基线 Prompt 无安全红线拦截（缺陷三成因之一）")
    info("业务场景问答：%.1fms / Token %d / Top-1=《%s》cos=%.4f"
         % (rec["total_ms"], rec["token_total"], ch["source_doc"], ch["cosine_similarity"]))
    return rec


def check_golden_set():
    rows = config.read_jsonl(config.GOLDEN_SET)
    check(len(rows) == 100, "黄金测试集 100 条（实际 %d）" % len(rows))
    if not rows:
        return rows
    cats = {}
    for r in rows:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    for name, expect in (("精确短码/元器件提问", 40), ("多表多参数联合核验提问", 30),
                         ("高危停机及应急场景", 30)):
        check(cats.get(name) == expect, "样本占比 %s = %s 条（红线 %s）"
              % (name, cats.get(name), expect))
    need = ["test_id", "category", "query", "query_metadata", "ground_truth"]
    check(all(all(k in r for k in need) for r in rows), "每条均符合工单 Schema 五字段")
    gt_need = ["expected_doc", "expected_section", "key_entities", "required_safety_step",
               "expected_spare_part_no"]
    check(all(all(k in r["ground_truth"] for k in gt_need) for r in rows),
          "ground_truth 五要素齐备（含备件物料号）")
    info("含备件物料号的样本：%d / 100"
         % sum(1 for r in rows if r["ground_truth"]["expected_spare_part_no"]))
    codes = {r["query_metadata"].get("fault_code") for r in rows} - {"-", None}
    check(len(codes) >= 20, "覆盖故障码/元器件代号 %d 种（≥20）" % len(codes))
    return rows


def check_eval(quick):
    summary_path = os.path.join(config.BUSINESS_DIR, "eval_summary.json")
    if quick and os.path.exists(summary_path):
        with io.open(summary_path, encoding="utf-8") as fh:
            s = json.load(fh)
        info("复用已有 eval_summary.json（--quick）")
    else:
        from app import eval_mvp_pipeline
        s = eval_mvp_pipeline.main(["--quiet"])
    hit = s.get("hit_at_3_rate", 0)
    check(0.76 <= hit <= 0.80, "Hit@3 = %.1f%% 落在 78.0%%±2.0%% 区间" % (hit * 100))
    check(0.20 <= s.get("miss_rate", 0) <= 0.24,
          "硬性检索失败率 = %.1f%%（约 22%%）" % (s.get("miss_rate", 0) * 100))
    d = s.get("defect_breakdown", {})
    info("缺陷归类：%s" % json.dumps(d, ensure_ascii=False))
    check(sum(d.values()) == s.get("miss", -1), "缺陷归类条数与失败数一致（%d）" % s.get("miss", 0))
    lat = s.get("latency_ms", {})
    check(lat.get("sla_8s_pass", False), "批量时延 P95=%.0fms / Max=%.0fms 均在 8s 内"
          % (lat.get("p95", 0), lat.get("max", 0)))
    return s


def check_badcases():
    pool = config.read_jsonl(config.BADCASES_POOL)
    check(len(pool) >= 20, "Badcase 抓包 %d 条（红线 ≥20）" % len(pool))
    types = {r.get("defect_type") for r in pool}
    for t in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
        check(t in types, "三大缺陷均有抓包：%s" % t)
    need = ["query", "retrieved_chunks", "answer", "defect_type", "root_cause", "console_log"]
    complete = [r for r in pool if all(k in r and r[k] for k in need)]
    check(len(complete) == len(pool), "每条 Badcase 均含完整上下文与日志（%d/%d）"
          % (len(complete), len(pool)))
    check(os.path.exists(os.path.join(config.BUSINESS_DIR, "badcases_pool.md")),
          "已导出 Markdown 排雷档案 badcases_pool.md")
    return pool


def check_debugger():
    p = os.path.join(HERE, "app_mvp_debugger.py")
    check(os.path.exists(p), "Streamlit 白盒调试工作台存在: app_mvp_debugger.py")
    if not os.path.exists(p):
        return
    with io.open(p, encoding="utf-8") as fh:
        src = fh.read()
    check("st.columns([1, 1]" in src, "左右分栏比例 1:1")
    check(src.count('"expect_defect"') >= 5, "预设 5 个工业代码 Badcase 按钮")
    for kw in ("故障码语义漂移", "表格/安全框被切碎", "缺乏动态动作"):
        check(kw in src, "一键打标按钮：%s" % kw)
    check("append_badcase" in src, "打标自动写入 badcases_pool.jsonl")
    check("st.metric" in src and "Token" in src, "展示运行耗时与 Token 消耗")
    check("cosine_similarity" in src, "Chunk 卡片展示余弦相似度")


def main(argv=None):
    ap = argparse.ArgumentParser(description="工单02 全链路验收自检")
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args(argv)
    if not os.path.exists(config.ARTIFACTS_INDEX):
        print("[validate] 未找到向量库，请先执行 python -m app.ingest")
        return 1
    check_build_artifacts()
    check_index()
    check_business_scenario()
    check_golden_set()
    check_eval(args.quick)
    check_badcases()
    check_debugger()
    out = "\n".join(report)
    with io.open(os.path.join(config.BUSINESS_DIR, "acceptance_report.txt"), "w",
                 encoding="utf-8") as fh:
        fh.write(out)
    print(out)
    print("\nRESULT: %s" % ("ALL PASS" if ok else "HAS FAILURES"))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
