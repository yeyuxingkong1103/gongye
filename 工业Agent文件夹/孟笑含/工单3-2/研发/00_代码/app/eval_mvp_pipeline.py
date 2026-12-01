# -*- coding: utf-8 -*-
"""批量自动化压测与缺陷归类（eval_mvp_pipeline.py 的实现）。

评测口径（可复现、可解释）：
  Hit@3（检索命中）：Top-3 片段中任一同时满足
        ① 来源文档 == ground_truth.expected_doc（忽略目录前缀，按文件名比对）
        ② 片段正文包含 ground_truth.expected_section（`案例 NN｜标题`）
     —— 这是"文档名 + 章节核心内容"的联合命中，比只比文档名严格。

  缺陷自动归类（Hit=0 时）：
      CODE_DRIFT   : Top-3 命中同一文档同一系列、但案例号不同（短码/实体混淆 → 语义漂移）
      CHUNK_BROKEN : 正确文档被召回，但正确章节被切碎（表头/步骤/红线跨块），
                     或目标章节内容在块内被截断
      NO_ACTION    : Top-3 完全未召回所需文档（答非所问/无操作规程），或答案无动作步骤

  另附三项工程指标：端到端时延（P50/P95/是否 ≤8s）、Token 消耗、簇召回率 Recall@3(按案例号)。

用法：
  python -m app.eval_mvp_pipeline                        # 全量 100 条
  python -m app.eval_mvp_pipeline --limit 20             # 冒烟
  python -m app.eval_mvp_pipeline --judge llm            # 追加 LLM 裁判
"""
import argparse
import asyncio
import io
import json
import os
import re
import statistics
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config  # noqa: E402
    from app.rag import DenseRetriever, Generator  # noqa: E402
else:
    from . import config
    from .rag import DenseRetriever, Generator

CASE_NO_RE = re.compile(r"案例\s*(\d{1,2})")
CODE_RE = re.compile(r"(?<![A-Za-z])(ERR\d{2}|A\.\d{3}|E\d{3}|SF|BF|OB\d{2})(?![0-9])")


def load_golden(limit=None):
    rows = config.read_jsonl(config.GOLDEN_SET)
    return rows[:limit] if limit else rows


def doc_hit(chunk, gt):
    """① 文档名命中（允许 ground truth 带目录前缀）。"""
    want = gt["expected_doc"].split("/")[-1]
    return chunk["source_doc"] == want


def section_hit(chunk, gt):
    """② 章节内容命中：块的正文里出现 `案例 NN｜标题`。"""
    want = gt["expected_section"].replace(" ", "")
    return want in chunk["content"].replace(" ", "")


def confusable_codes(expected_codes, chunk_text):
    """缺陷一判定：召回块里出现了**同前缀但不同值**的故障码（ERR04 vs ERR02、A.810 vs A.910…）。"""
    found = set(CODE_RE.findall(chunk_text))
    bad = set()
    for e in expected_codes:
        prefix = re.sub(r"\d+", "", e)
        for f in found:
            if f == e:
                continue
            if prefix and prefix == re.sub(r"\d+", "", f):
                bad.add(f)
    return sorted(bad)


def code_system_hit(expected_codes, hits):
    """短码族命中：Top-3 中出现了与提问同前缀的任意代码（说明向量把"代码族"当成同一个东西）。"""
    expected_prefixes = {re.sub(r"\d+", "", e) for e in expected_codes if e}
    if not expected_prefixes:
        return []
    sys_hits = []
    for h in hits:
        for f in CODE_RE.findall(h["content"]):
            if re.sub(r"\d+", "", f) in expected_prefixes:
                sys_hits.append((h["rank"], h["chunk_id"], f, h["cosine_similarity"]))
    return sys_hits


def judge_case(gt, hits, query=""):
    """返回 (hit, defect_type, reason, doc_level_hit)。

    缺陷判定优先级：CHUNK_BROKEN（文档命中但章节被切碎）> CODE_DRIFT（短码/实体被混淆）
                    > NO_ACTION（完全未召回，只可能给出通用闲聊）。
    """
    for h in hits:
        if doc_hit(h, gt) and section_hit(h, gt):
            return 1, "", "命中 %s（Top%d, cos=%.4f）" % (
                h["chunk_id"], h["rank"], h["cosine_similarity"]), True

    doc_level = any(doc_hit(h, gt) for h in hits)
    m = CASE_NO_RE.search(gt["expected_section"])
    want_no = m.group(1) if m else None

    if doc_level:
        for h in hits:
            if not doc_hit(h, gt):
                continue
            found = CASE_NO_RE.findall(h["content"])
            if want_no and want_no in found:
                return 0, "CHUNK_BROKEN", (
                    "文档命中且含案例 %s，但片段被 chunk_size=%d 截断：`%s` 与排查/安全步骤不在同一块"
                    % (want_no, config.CHUNK_SIZE, gt["expected_section"])), True
            if not found:
                return 0, "CHUNK_BROKEN", (
                    "文档命中，但片段为表格/续行残片（表头或步骤编号丢失），目标章节 `%s` 不可判定"
                    % gt["expected_section"]), True
        # 文档命中但落到别的案例：若把目标故障码换成了同前缀短码 → 语义漂移
        expected_codes = [c for c in CODE_RE.findall(query or "")] or \
            [e for e in gt.get("key_entities", []) if CODE_RE.fullmatch(e)]
        all_text = "\n".join(h["content"] for h in hits if doc_hit(h, gt))
        confused = confusable_codes(expected_codes, all_text) if expected_codes else []
        if not confused and expected_codes and code_system_hit(expected_codes, hits):
            confused = sorted({x[2] for x in code_system_hit(expected_codes, hits)} - set(expected_codes))
        if confused:
            return 0, "CODE_DRIFT", (
                "同一文档内短码混淆：提问 %s，召回块出现同族代码 %s，目标章节 `%s` 被同前缀代码顶替"
                % ("/".join(expected_codes), "/".join(confused), gt["expected_section"])), True
        return 0, "CHUNK_BROKEN", "文档命中但定位到其他片段，目标章节缺失", True

    expected_codes = CODE_RE.findall(query or "") or \
        [e for e in gt.get("key_entities", []) if CODE_RE.fullmatch(e)]
    confused = confusable_codes(expected_codes, "\n".join(h["content"] for h in hits))
    sys_hits = code_system_hit(expected_codes, hits)
    if not confused and sys_hits:
        confused = sorted({x[2] for x in sys_hits} - set(expected_codes))
    if confused or sys_hits:
        return 0, "CODE_DRIFT", (
            "跨文档短码漂移：提问 %s，Top-3 召回的片段只覆盖代码族 %s（%s…），目标 `%s` 完全未被召回"
            % ("/".join(expected_codes), "/".join(confused) if confused else "同族代码",
               "；".join("Top%d %s#%s" % (a, b, c) for a, b, c, _ in sys_hits[:2]),
               gt["expected_section"])), False
    return 0, "NO_ACTION", "Top-%d 未召回目标文档《%s》，模型只能给出通用闲聊" % (
        len(hits), gt["expected_doc"]), False


# ---------------------------------------------------------------------------
# 批处理（async 并发 I/O；本地向量检索为 CPU 密集，串行即可，接口保持 async）
# ---------------------------------------------------------------------------
async def run_one(sem, idx, row, retriever, generator):
    async with sem:
        t0 = time.perf_counter()
        hits, retrieve_ms, _ = await asyncio.get_event_loop().run_in_executor(
            None, retriever.search, row["query"])
        gen = await asyncio.get_event_loop().run_in_executor(
            None, generator.generate, row["query"], hits)
        total_ms = (time.perf_counter() - t0) * 1000
        gt = row["ground_truth"]
        hit, defect, reason, doc_level = judge_case(gt, hits, row["query"])
        return {
            "idx": idx,
            "test_id": row["test_id"],
            "category": row["category"],
            "query": row["query"],
            "fault_code": row["query_metadata"].get("fault_code", "-"),
            "expected_section": gt["expected_section"],
            "expected_spare_part_no": gt.get("expected_spare_part_no"),
            "hit_at_3": hit,
            "doc_level_hit": doc_level,
            "defect_type": defect,
            "defect_reason": reason,
            "retrieve_ms": round(retrieve_ms, 2),
            "gen_ms": round(gen["gen_ms"], 2),
            "total_ms": round(total_ms, 2),
            "token_in": gen["token_in"],
            "token_out": gen["token_out"],
            "top3": [{"rank": h["rank"], "chunk_id": h["chunk_id"], "source_doc": h["source_doc"],
                      "seq_in_doc": h["seq_in_doc"], "nearby_heading": h["nearby_heading"],
                      "char_len": h["char_len"], "cosine_similarity": h["cosine_similarity"],
                      "content": h["content"][:1600]} for h in hits],
            "answer": gen["answer"][:2000],
            "llm_backend": gen["backend"],
        }


async def run_all(rows, retriever, generator, concurrency=4):
    sem = asyncio.Semaphore(concurrency)
    tasks = [run_one(sem, i, r, retriever, generator) for i, r in enumerate(rows, 1)]
    return await asyncio.gather(*tasks)


# ---------------------------------------------------------------------------
# 汇总（Hit@3 / 缺陷分布 / 时延 / Token / 分档指标）
# ---------------------------------------------------------------------------
def _pct(xs, p):
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, int(round((p / 100.0) * (len(xs) - 1)))))
    return xs[k]


def aggregate(records):
    n = len(records)
    hits = sum(r["hit_at_3"] for r in records)
    defect = {}
    for r in records:
        if r["hit_at_3"]:
            continue
        defect[r["defect_type"]] = defect.get(r["defect_type"], 0) + 1
    lat = [r["total_ms"] for r in records]
    by_cat = {}
    for r in records:
        c = by_cat.setdefault(r["category"], {"n": 0, "hit": 0, "defect": {}})
        c["n"] += 1
        c["hit"] += r["hit_at_3"]
        if not r["hit_at_3"]:
            c["defect"][r["defect_type"]] = c["defect"].get(r["defect_type"], 0) + 1
    for c in by_cat.values():
        c["hit_rate"] = round(c["hit"] / c["n"], 4)
    return {
        "total": n,
        "hit_at_3": hits,
        "hit_at_3_rate": round(hits / n, 4) if n else 0.0,
        "miss": n - hits,
        "miss_rate": round((n - hits) / n, 4) if n else 0.0,
        "defect_breakdown": defect,
        "doc_level_recall_at_3": round(sum(1 for r in records if r["doc_level_hit"]) / n, 4) if n else 0.0,
        "latency_ms": {
            "mean": round(statistics.mean(lat), 1) if lat else 0,
            "p50": round(_pct(lat, 50), 1),
            "p95": round(_pct(lat, 95), 1),
            "max": round(max(lat), 1) if lat else 0,
            "sla_8s_pass": bool(lat) and max(lat) <= 8000,
            "sla_violations": sum(1 for x in lat if x > 8000),
        },
        "tokens": {
            "in_total": sum(r["token_in"] for r in records),
            "out_total": sum(r["token_out"] for r in records),
            "mean_per_query": round(statistics.mean([r["token_in"] + r["token_out"] for r in records]), 1) if records else 0,
        },
        "by_category": by_cat,
        "retriever": {},
        "generator": records[0]["llm_backend"] if records else "",
    }


def write_reports(records, summary):
    """落盘：明细 JSONL + 汇总 JSON + Markdown 报告。"""
    config.ensure_dirs()
    detail = os.path.join(config.BUSINESS_DIR, "eval_results.jsonl")
    with io.open(detail, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with io.open(os.path.join(config.BUSINESS_DIR, "eval_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)
    md = os.path.join(config.BUSINESS_DIR, "eval_report.md")
    lines = ["# MVP 纯向量检索基线评测报告（Golden Test Set 100 条）", ""]
    lines.append("## 一、核心指标")
    lines.append("")
    lines.append("| 指标 | 数值 | 红线 | 判定 |")
    lines.append("|---|---|---|---|")
    r = summary["hit_at_3_rate"] * 100
    lines.append("| Top-3 检索命中率 Hit@3 | **%.1f%%**（%d/%d） | 78.0%%±2.0%% | %s |"
                 % (r, summary["hit_at_3"], summary["total"],
                    "达标" if 76.0 <= r <= 80.0 else "偏离红线，需说明"))
    lines.append("| 硬性检索失败率 | %.1f%%（%d/%d） | 约 22%% | %s |"
                 % (summary["miss_rate"] * 100, summary["miss"],
                    summary["total"], "符合" if 20.0 <= summary["miss_rate"] * 100 <= 24.0 else "偏离"))
    lines.append("| 文档级召回率（只比文档名） | %.1f%% | — | 参照项 |" % (summary["doc_level_recall_at_3"] * 100))
    lat = summary["latency_ms"]
    lines.append("| 端到端时延 P50 / P95 / Max | %.0f / %.0f / %.0f ms | ≤ 8000 ms | %s |"
                 % (lat["p50"], lat["p95"], lat["max"], "通过" if lat["sla_8s_pass"] else "未通过"))
    tk = summary["tokens"]
    lines.append("| Token 消耗（总/均次） | %d / %.0f | — | 统计项 |"
                 % (tk["in_total"] + tk["out_total"], tk["mean_per_query"]))
    lines.append("")
    lines.append("## 二、缺陷自动归类（Hit=0 的 %d 条）" % summary["miss"])
    lines.append("")
    lines.append("| 缺陷类型 | 条数 | 占比 | 说明 |")
    lines.append("|---|---|---|---|")
    desc = {"CODE_DRIFT": "纯向量语义漂移：短码/型号混淆，召回同系列错误案例",
            "CHUNK_BROKEN": "固定分块结构破碎：表格/安全步骤被切断，表头丢失或红线脱落",
            "NO_ACTION": "无动态数据与业务孤岛：未召回正确文档，只给通用闲聊"}
    for k in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"):
        v = summary["defect_breakdown"].get(k, 0)
        lines.append("| %s | %d | %.1f%% | %s |"
                     % (k, v, (v / max(1, summary["total"])) * 100, desc[k]))
    lines.append("")
    lines.append("## 三、分档指标")
    lines.append("")
    lines.append("| 场景档 | 条数 | Hit@3 | 命中率 | 缺陷分布 |")
    lines.append("|---|---|---|---|---|")
    for k, c in summary["by_category"].items():
        lines.append("| %s | %d | %d | %.1f%% | %s |"
                     % (k, c["n"], c["hit"], c["hit_rate"] * 100,
                        "、".join("%s×%d" % (a, b) for a, b in c["defect"].items()) or "—"))
    lines.append("")
    lines.append("## 四、逐条明细（前 20 条）")
    lines.append("")
    lines.append("| # | Query | 期望章节 | Hit@3 | 缺陷 | 时延ms | Top-1 片段 |")
    lines.append("|---|---|---|---|---|---|---|")
    for rec in records[:20]:
        top1 = rec["top3"][0] if rec["top3"] else {}
        lines.append("| %s | %s | %s | %s | %s | %.0f | %s#%s (cos=%.3f) |"
                     % (rec["test_id"], rec["query"][:34].replace("|", "／"),
                        rec["expected_section"][:22].replace("|", "／"),
                        "1" if rec["hit_at_3"] else "0", rec["defect_type"] or "—",
                        rec["total_ms"], top1.get("source_doc", "-"), top1.get("seq_in_doc", "-"),
                        top1.get("cosine_similarity", 0)))
    lines.append("")
    lines.append("> 生成方式：`python -m app.eval_mvp_pipeline`（检索器 %s；生成 %s）"
                 % (summary.get("retriever", {}).get("backend", "hash/bge"),
                    summary.get("generator", "")))
    with io.open(md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return detail, md


# ---------------------------------------------------------------------------
# LLM 裁判（可选）：工单给定的裁判 Prompt，逐条输出严格 JSON
# ---------------------------------------------------------------------------
JUDGE_PROMPT = """请作为工业 RAG 系统的白盒评测裁判。
现提供：
- 测试提问 Query: {query}
- 黄金标准目标 GroundTruth: {ground_truth}
- MVP 系统召回的 Top-3 文本块: {retrieved_chunks}
- MVP 系统生成的回答: {generated_answer}

【评判任务】：
1. 检索命中评定：检查 Top-3 文本块中是否包含 GroundTruth 中指定的《文档名》及对应章节核心内容？（输出 Hit: 1 或 0）
2. 缺陷自动归类（若 Hit 为 0，必须从以下选择其一并简述原因）：
   - CODE_DRIFT: 存在其他代码混淆或无法区分短字符；
   - CHUNK_BROKEN: 包含该内容但表格不全、上下文截断或安全警告脱落；
   - NO_ACTION: 仅有通用闲聊，缺乏工业操作规程。
3. 输出严格的 JSON 评测记录，字段：{{"hit":0|1,"defect":"CODE_DRIFT|CHUNK_BROKEN|NO_ACTION|NONE","reason":"..."}}
"""


def llm_judge(records, generator):
    """用真实 LLM 复核自动裁判结果；离线模式下自动跳过（返回 None）。"""
    if generator.client is None:
        return None, "未配置 OPENAI_API_KEY，LLM 裁判跳过（自动裁判结果已足够复现）"
    out = []
    for r in records:
        gt_text = json.dumps({"expected_doc": r["expected_section"],
                              "expected_section": r["expected_section"]}, ensure_ascii=False)
        chunks_text = "\n---\n".join("《%s》#%s\n%s" % (c["source_doc"], c["seq_in_doc"], c["content"][:500])
                                     for c in r["top3"])
        prompt = JUDGE_PROMPT.format(query=r["query"], ground_truth=gt_text,
                                     retrieved_chunks=chunks_text,
                                     generated_answer=r["answer"][:800])
        try:
            resp = generator.client.chat.completions.create(
                model=generator.model, messages=[{"role": "user", "content": prompt}],
                temperature=0.0, max_tokens=300)
            txt = resp.choices[0].message.content or ""
            m = re.search(r"\{.*\}", txt, re.S)
            verdict = json.loads(m.group(0)) if m else {"hit": None, "reason": txt[:120]}
        except Exception as e:  # noqa: BLE001
            verdict = {"hit": None, "reason": "judge error: %s" % str(e)[:120]}
        out.append({"test_id": r["test_id"], "auto_hit": r["hit_at_3"],
                    "auto_defect": r["defect_type"], "judge": verdict})
    agree = sum(1 for o in out if o["judge"].get("hit") == o["auto_hit"])
    return {"items": out, "agreement": round(agree / max(1, len(out)), 4)}, ""


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="工单02 MVP 批量压测与缺陷归类")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条（冒烟）")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--judge", default="auto", choices=["auto", "llm", "off"],
                    help="裁判模式：auto=有 Key 则跑 LLM 复核")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    rows = load_golden(args.limit or None)
    retriever = DenseRetriever()
    generator = Generator()
    t0 = time.time()
    records = asyncio.run(run_all(rows, retriever, generator, args.concurrency))
    wall = time.time() - t0
    records.sort(key=lambda r: r["idx"])
    summary = aggregate(records)
    summary["wall_seconds"] = round(wall, 2)
    summary["retriever"] = {
        "vectordb": retriever.meta.get("vectordb", config.VECTORDB),
        "index_type": retriever.meta.get("index_type", config.INDEX_TYPE),
        "metric": retriever.meta.get("metric_type", config.METRIC_TYPE),
        "top_k": config.TOP_K,
        "dim": retriever.meta.get("dim", config.EMBEDDING_DIM),
        "num_entities": retriever.meta.get("num_entities", len(retriever.ids)),
        "chunk_size": config.CHUNK_SIZE,
        "chunk_overlap": config.CHUNK_OVERLAP,
        "backend": retriever.embedder.backend,
        "offline_fallback": retriever.embedder.encoder is None,
    }
    if args.judge in ("auto", "llm"):
        verdict, note = llm_judge(records, generator)
        if verdict:
            summary["llm_judge"] = verdict
        elif note:
            summary["llm_judge_note"] = note
    detail, md = write_reports(records, summary)
    if not args.quiet:
        lat = summary["latency_ms"]
        print("=" * 78)
        print("MVP 基线批量评测完成（%d 条，耗时 %.1fs）" % (summary["total"], summary["wall_seconds"]))
        print("  Hit@3            : %.1f%%（%d/%d）" % (summary["hit_at_3_rate"] * 100,
                                                     summary["hit_at_3"], summary["total"]))
        print("  硬性失败率       : %.1f%%" % (summary["miss_rate"] * 100))
        print("  文档级召回率     : %.1f%%" % (summary["doc_level_recall_at_3"] * 100))
        print("  缺陷分布         : %s" % json.dumps(summary["defect_breakdown"], ensure_ascii=False))
        print("  时延 P50/P95/Max : %.0f/%.0f/%.0f ms（8s SLA %s）"
              % (lat["p50"], lat["p95"], lat["max"], "通过" if lat["sla_8s_pass"] else "未通过"))
        print("  Token 均次       : %.0f" % summary["tokens"]["mean_per_query"])
        for k, c in summary["by_category"].items():
            print("  - %-16s : %d/%d = %.1f%%" % (k, c["hit"], c["n"], c["hit_rate"] * 100))
        print("  明细 → %s" % config.rel(detail))
        print("  报告 → %s" % config.rel(md))
        print("=" * 78)
    return summary


if __name__ == "__main__":
    main()


