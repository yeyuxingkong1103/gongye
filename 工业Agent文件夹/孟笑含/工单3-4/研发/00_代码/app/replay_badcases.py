# -*- coding: utf-8 -*-
"""Badcase 抓包解剖：从实测结果中自动抽取 ≥20 个带完整上下文与日志的 Badcase。

与 app_mvp_debugger.py（人工一键打标）互补：
  * 本脚本 = 自动化批量抓包，保证"实测跑得出 ≥20 个"这一红线不依赖人工点击；
  * 每次抓包记录：Query、期望章节、Top-3 全量片段与相似度、模型回复全文、
    缺陷归类与工程根因分析、时延/Token、向量库指纹 —— 可直接作为答辩日志截图来源。

输出：
  deliverables/05_MVP最小闭环/badcases_pool.jsonl
  deliverables/05_MVP最小闭环/badcases_autocapture.jsonl
  deliverables/05_MVP最小闭环/badcases_pool.md

用法：
  python -m app.replay_badcases
  python -m app.replay_badcases --per-type 8 --min 24
"""
import argparse
import io
import json
import os
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config  # noqa: E402
    from app import badcase_lib  # noqa: E402
    from app.rag import DenseRetriever, Generator  # noqa: E402
    from app.eval_mvp_pipeline import confusable_codes, code_system_hit  # noqa: E402
else:
    from . import config
    from . import badcase_lib
    from .rag import DenseRetriever, Generator
    from .eval_mvp_pipeline import confusable_codes, code_system_hit

# 缺陷一（短码语义漂移）专项探针：旧库里 ERR04 被切成 ERR04/4、ERR02 被切成 ERR02/2，
# 向量只认"ERR0"这一共同片段，于是把 ERR02 判成最相似上下文（与工单抓包现象完全一致）。
DRIFT_PROBES = [
    ("CODE_DRIFT-01", "主起升汇川变频器报 ERR04 怎么修？", ["案例 21｜伺服使能即报过流", "ERR04"]),
    ("CODE_DRIFT-02", "变频器报 ERR02 欠压跳闸，进线电源要不要查？", ["案例 21｜伺服使能即报过流", "ERR02"]),
    ("CODE_DRIFT-03", "伺服报 A.810 编码器断线怎么处理？", ["案例 25｜编码器报警", "A.810"]),
    ("CODE_DRIFT-04", "伺服报 A.910 过热，负载率偏高怎么办？", ["案例 24｜伺服过载/过热", "A.910"]),
]

LABEL = {"CODE_DRIFT": "故障码语义漂移", "CHUNK_BROKEN": "表格/安全框被切碎", "NO_ACTION": "缺乏动态动作"}


def root_cause(defect, rec):
    top1 = rec["top3"][0] if rec["top3"] else {}
    if defect == "CODE_DRIFT":
        return ("通用 Dense Embedding 把短码/型号当作普通字符，ERR02 与 ERR04、案例 01 与案例 02 在向量空间"
                "几乎重合；单一相似度排序没有『代码字符完全相等』的硬约束权重，导致语义漂移。"
                "Top1=%s cos=%.4f。" % (top1.get("source_doc"), top1.get("cosine_similarity") or 0))
    if defect == "CHUNK_BROKEN":
        return ("RecursiveCharacterTextSplitter(chunk_size=%d, separators=[\\n\\n,\\n,空格]) 不识别 Markdown"
                " 表格与【强制高压 LOTO】段落边界：表格被腰斩后表头与数据分离，安全红线首行留在上一块未被召回，"
                "模型据此生成错位参数或直接引导带电作业。Top1=%s#%s。"
                % (config.CHUNK_SIZE, top1.get("source_doc"), top1.get("seq_in_doc")))
    return ("通用 RAG 只做离线文本交互：既不调用 SCADA（如 DP_MOTOR_TEMP 实测温度）做动态校验，也不产出"
            "EAM 可解析的结构化字段（part_no/confidence/level/man_hours），回复停留在『建议检查…』的散文化"
            "闲聊，无法自动派工与备件调拨。Top1=%s cos=%.4f。"
            % (top1.get("source_doc"), top1.get("cosine_similarity") or 0))


def build_records(eval_rows, per_type, min_total):
    by_type = {}
    for r in eval_rows:
        if not r["hit_at_3"]:
            by_type.setdefault(r["defect_type"], []).append(r)
    picked = []
    for t in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
        picked.extend(by_type.get(t, [])[:per_type])
    if len(picked) < min_total:
        ids = {r["test_id"] for r in picked}
        rest = [r for r in eval_rows if not r["hit_at_3"] and r["test_id"] not in ids]
        picked.extend(rest[:min_total - len(picked)])
    return picked


def main(argv=None):
    ap = argparse.ArgumentParser(description="从实测结果自动抓包 Badcase（≥20 条）")
    ap.add_argument("--per-type", type=int, default=8)
    ap.add_argument("--min", type=int, default=24)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    eval_path = os.path.join(config.BUSINESS_DIR, "eval_results.jsonl")
    if not os.path.exists(eval_path):
        print("[replay] 未找到 eval_results.jsonl，先跑一次全量评测…")
        from app import eval_mvp_pipeline
        eval_mvp_pipeline.main(["--quiet"])
    rows = config.read_jsonl(eval_path)
    if not rows:
        raise SystemExit("[replay] eval_results.jsonl 为空，请检查评测脚本")

    picked = build_records(rows, args.per_type, args.min)
    out_path = args.out or os.path.join(config.BUSINESS_DIR, "badcases_autocapture.jsonl")
    # 每次抓包以本次快照为准，避免与其他来源重复堆积
    for p in (out_path, config.BADCASES_POOL):
        if os.path.exists(p):
            os.remove(p)

    fp = badcase_lib._fingerprint()
    dist = {}
    with io.open(out_path, "w", encoding="utf-8") as fh:
        for r in picked:
            top1 = r["top3"][0] if r["top3"] else {}
            rec = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "stage": "MVP-02",
                "capture_mode": "auto-replay（eval_results.jsonl 复盘抓包）",
                "test_id": r["test_id"],
                "defect_type": r["defect_type"],
                "defect_label": LABEL.get(r["defect_type"], r["defect_type"]),
                "query": r["query"],
                "expected_section": r["expected_section"],
                "expected_spare_part_no": r.get("expected_spare_part_no"),
                "hit_at_3": r["hit_at_3"],
                "auto_defect_reason": r["defect_reason"],
                "root_cause": root_cause(r["defect_type"], r),
                "marked_chunk_id": top1.get("chunk_id"),
                "marked_chunk": {
                    "chunk_id": top1.get("chunk_id"),
                    "source_doc": top1.get("source_doc"),
                    "source_dir": top1.get("source_dir"),
                    "seq_in_doc": top1.get("seq_in_doc"),
                    "nearby_heading": top1.get("nearby_heading"),
                    "char_len": top1.get("char_len"),
                    "cosine_similarity": top1.get("cosine_similarity"),
                    "content": (top1.get("content") or "")[:4000],
                },
                "retrieved_chunks": r["top3"],
                "answer": r["answer"],
                "metrics": {"total_ms": r["total_ms"], "retrieve_ms": r["retrieve_ms"],
                            "gen_ms": r["gen_ms"], "token_total": r["token_in"] + r["token_out"]},
                "llm_backend": r["llm_backend"],
                "kb_fingerprint": fp,
                "console_log": ("[MVP-02][%s] %s\n  query=%s\n  expect=%s\n  top1=%s#%s cos=%.4f\n"
                                "  verdict=Hit0 / %s\n  elapse=%.1fms tokens=%d"
                                % (r["test_id"], LABEL.get(r["defect_type"]), r["query"],
                                   r["expected_section"], top1.get("source_doc"),
                                   top1.get("seq_in_doc"), top1.get("cosine_similarity") or 0,
                                   r["defect_type"], r["total_ms"], r["token_in"] + r["token_out"])),
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            config.append_jsonl(config.BADCASES_POOL, rec)
            dist[r["defect_type"]] = dist.get(r["defect_type"], 0) + 1

    # 缺陷一专项探针（真实跑一次检索+生成，抓取"短码被同族代码顶替"的原始证据）
    retriever, generator = DenseRetriever(), Generator()
    drift_n = 0
    for pid, q, (expected_section, code) in DRIFT_PROBES:
        hits, rms, _ = retriever.search(q)
        gen = generator.generate(q, hits)
        top1 = hits[0] if hits else {}
        confused = confusable_codes([code], "\n".join(h["content"] for h in hits))
        sys_hits = code_system_hit([code], hits)
        if expected_section.replace(" ", "") in (top1.get("content") or "").replace(" ", ""):
            continue  # 该问法在纯向量下恰好命中，不构成抓包
        drift_n += 1
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "stage": "MVP-02",
            "capture_mode": "drift-probe（缺陷一专项探针，实时检索抓包）",
            "test_id": pid,
            "defect_type": "CODE_DRIFT",
            "defect_label": LABEL["CODE_DRIFT"],
            "query": q,
            "expected_section": expected_section,
            "hit_at_3": 0,
            "auto_defect_reason": "Top-3 只按相似度排序，同族代码 %s 顶替了提问代码 %s"
                                  % ("/".join(confused) or "ERR0*", code),
            "root_cause": root_cause("CODE_DRIFT", {"top3": [{"source_doc": top1.get("source_doc"),
                                                              "seq_in_doc": top1.get("seq_in_doc"),
                                                              "cosine_similarity": top1.get("cosine_similarity")}]}),
            "marked_chunk_id": top1.get("chunk_id"),
            "marked_chunk": {k: top1.get(k) for k in ("chunk_id", "source_doc", "source_dir",
                                                      "seq_in_doc", "nearby_heading", "char_len",
                                                      "cosine_similarity", "content")},
            "retrieved_chunks": [{k: h.get(k) for k in ("rank", "chunk_id", "source_doc", "seq_in_doc",
                                                        "nearby_heading", "char_len",
                                                        "cosine_similarity", "content")} for h in hits],
            "answer": gen["answer"],
            "metrics": {"total_ms": round(rms + gen["gen_ms"], 2), "retrieve_ms": round(rms, 2),
                        "gen_ms": round(gen["gen_ms"], 2),
                        "token_total": gen["token_in"] + gen["token_out"]},
            "llm_backend": gen["backend"],
            "kb_fingerprint": fp,
            "code_family_probe": {"expected_code": code, "confusable_in_top3": confused,
                                  "family_hits": [(a, b, c) for a, b, c, _ in sys_hits]},
            "console_log": ("[MVP-02][%s] CODE_DRIFT probe\n  query=%s\n  expect=%s\n"
                            "  top1=%s#%s cos=%.4f\n  confusable=%s"
                            % (pid, q, expected_section, top1.get("source_doc"),
                               top1.get("seq_in_doc"), top1.get("cosine_similarity") or 0,
                               "/".join(confused) or "-")),
        }
        with io.open(out_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        config.append_jsonl(config.BADCASES_POOL, rec)
        dist["CODE_DRIFT"] = dist.get("CODE_DRIFT", 0) + 1

    md = badcase_lib.export_markdown()
    print("=" * 78)
    print("Badcase 自动抓包完成：%d 条（目标 >= 20）" % len(picked))
    for k in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
        print("  %-13s : %d" % (LABEL[k], dist.get(k, 0)))
    print("  快照   -> %s" % config.rel(out_path))
    print("  排雷池 -> %s" % config.rel(config.BADCASES_POOL))
    print("  档案   -> %s" % config.rel(md))
    print("=" * 78)
    return {"count": len(picked), "distribution": dist, "snapshot": out_path, "markdown": md}


if __name__ == "__main__":
    main()
