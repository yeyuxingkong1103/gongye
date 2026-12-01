# -*- coding: utf-8 -*-
"""
批量自动化压测与缺陷归类脚本
============================
工单02 要求：
    1. 异步遍历跑完 100 条黄金测试集；
    2. 自动计算 Top-3 检索命中率、耗时、Token；
    3. 对未命中样本按 CODE_DRIFT / CHUNK_BROKEN / DATA_SILO 自动归类；
    4. 产出 eval_results_raw.json 与 summary.json。

命中判定（严格口径，与工单定义一致）：
    Top-3 中必须同时满足 ①来源文档 = expected_doc；②该片段包含 expected_section 的首个关键锚点
    （如"案例 21"）。只对文档不对章节，不算命中。

用法：
    python scripts/eval_mvp_pipeline.py [--limit 100]
"""
import argparse
import asyncio
import json
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mvp_rag.config import SETTINGS  # noqa: E402
from src.mvp_rag.pipeline import MvpPipeline  # noqa: E402

CODE_PATTERN = re.compile(r"(ERR\d{2}|KM\d+|QF\d+|BF|SF|AL\.\d+)")


def load_golden(path: Path) -> list:
    """读取 .jsonl 评测集。"""
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class Evaluator:
    """白盒评测器：规则判定 + 缺陷归类（离线可复现，不依赖外部裁判模型）。"""

    def __init__(self, pipeline: MvpPipeline):
        self.pipeline = pipeline

    @staticmethod
    def judge(record: dict, hits: list) -> dict:
        """判定是否命中，并在未命中时给出缺陷类型与原因。"""
        gt = record["ground_truth"]
        doc = gt["expected_doc"]
        keywords = gt.get("section_keywords") or [gt["expected_section"]]
        anchor = keywords[0]
        top_docs = [h.chunk.source for h in hits]
        ctx = "\n".join(h.chunk.text for h in hits)

        # 命中：目标文档片段同时满足 ①含章节关键词；②含该章节的核心实体（阈值/型号/代码）
        # 这个口径对应工单定义："Top-3 是否包含 GroundTruth 指定文档名及对应章节核心内容"
        entities = [e for e in gt.get("key_entities", []) if e]
        hit = False
        for h in hits:
            if h.chunk.source != doc:
                continue
            text = h.chunk.text
            if not any(kw in text for kw in keywords if kw):
                continue
            if entities and not any(e in text for e in entities):
                continue
            hit = True
            break
        if hit:
            return {"hit": 1, "defect_type": None, "reason": "Top-3 命中目标文档且包含章节锚点"}

        # 优先判定"语义漂移"：问题带短码/期望是某案例，但召回的是另一个案例或另一个短码
        asked_codes = set(CODE_PATTERN.findall(record["query"]))
        found_codes = set(CODE_PATTERN.findall(ctx))
        exp_case = re.search(r"案例 (\d{2})", gt["expected_section"])
        found_cases = set(re.findall(r"案例 (\d{2})", ctx))
        if exp_case and found_cases and exp_case.group(1) not in found_cases:
            return {"hit": 0, "defect_type": "CODE_DRIFT",
                    "reason": "期望案例 %s，Top-3 召回案例 %s（纯向量把相近故障语义判为同一案例）"
                              % (exp_case.group(1), "/".join(sorted(found_cases)[:3]))}
        if asked_codes and found_codes and asked_codes != found_codes:
            return {"hit": 0, "defect_type": "CODE_DRIFT",
                    "reason": "提问代码 %s，召回片段出现 %s（纯向量把相近短码判为同一语义）"
                              % ("/".join(sorted(asked_codes)), "/".join(sorted(found_codes)[:3]))}
        if not found_codes and asked_codes:
            return {"hit": 0, "defect_type": "CODE_DRIFT",
                    "reason": "库内无该短码 %s，向量检索无法按字符精确匹配" % "/".join(sorted(asked_codes))}

        if doc in top_docs:
            return {"hit": 0, "defect_type": "CHUNK_BROKEN",
                    "reason": "召回了正确文档，但 Top-3 片段缺少章节锚点「%s」（固定切块切断上下文）" % anchor}

        if not re.search(r"(步骤|处理|措施|检查|更换|测量|应|必须)", ctx):
            return {"hit": 0, "defect_type": "DATA_SILO",
                    "reason": "召回内容无可执行工业规程，且无 SCADA/ERP/EAM 动态数据可校验"}
        return {"hit": 0, "defect_type": "DATA_SILO",
                "reason": "Top-3 未命中目标文档，回答仅基于静态文本、无动态数据也无结构化动作"}

    async def run_one(self, record: dict, sem: asyncio.Semaphore) -> dict:
        """异步执行单条样本（同步管线放到线程池，避免阻塞事件循环）。"""
        async with sem:
            result = await asyncio.to_thread(self.pipeline.query, record["query"])
        verdict = self.judge(record, result.hits)
        return {
            "test_id": record["test_id"],
            "category": record["category"],
            "query": record["query"],
            "expected_doc": record["ground_truth"]["expected_doc"],
            "expected_section": record["ground_truth"]["expected_section"],
            "hit": verdict["hit"],
            "defect_type": verdict["defect_type"],
            "reason": verdict["reason"],
            "latency_ms": result.latency_ms,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "answer": result.answer,
            "retrieved_chunks": [h.to_dict() for h in result.hits],
        }

    async def run_all(self, records: list, concurrency: int = 8) -> list:
        """并发跑完全部样本，保持与输入同序。"""
        sem = asyncio.Semaphore(concurrency)
        tasks = [self.run_one(r, sem) for r in records]
        return await asyncio.gather(*tasks)


def summarize(results: list, stats: dict) -> dict:
    """汇总指标：总体命中率、分类命中率、时延、Token、缺陷分布。"""
    hits = sum(r["hit"] for r in results)
    lat = [r["latency_ms"] for r in results]
    p95 = statistics.quantiles(lat, n=20)[18] if len(lat) >= 20 else max(lat)
    by_cat = {}
    for r in results:
        c = by_cat.setdefault(r["category"], {"total": 0, "hit": 0})
        c["total"] += 1
        c["hit"] += r["hit"]
    for c in by_cat.values():
        c["hit_rate"] = round(c["hit"] / c["total"] * 100, 1)

    defects = {}
    for r in results:
        if r["defect_type"]:
            defects[r["defect_type"]] = defects.get(r["defect_type"], 0) + 1

    return {
        "run_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(results),
        "hit": hits,
        "hit_rate": round(hits / len(results) * 100, 1),
        "fail": len(results) - hits,
        "fail_rate": round((len(results) - hits) / len(results) * 100, 1),
        "by_category": by_cat,
        "defect_distribution": defects,
        "latency_avg_ms": round(statistics.mean(lat), 1),
        "latency_p95_ms": round(p95, 1),
        "latency_max_ms": round(max(lat), 1),
        "token_prompt_avg": round(statistics.mean([r["prompt_tokens"] for r in results]), 1),
        "token_completion_avg": round(statistics.mean([r["completion_tokens"] for r in results]), 1),
        "pipeline": stats,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0 表示全量）")
    args = parser.parse_args()

    records = load_golden(SETTINGS.golden_path)
    if args.limit:
        records = records[:args.limit]

    pipeline = MvpPipeline()
    stats = pipeline.build_index()

    print("[eval] 开始评测 %d 条样本（并发 8）..." % len(records))
    results = asyncio.run(Evaluator(pipeline).run_all(records))
    summary = summarize(results, stats)

    SETTINGS.eval_out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = SETTINGS.eval_out_dir / "eval_results_raw.json"
    sum_path = SETTINGS.eval_out_dir / "eval_summary.json"
    raw_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    sum_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("[eval] Hit@3 = %d/%d = %.1f%%   失败率 %.1f%%" % (summary["hit"], summary["total"],
                                                          summary["hit_rate"], summary["fail_rate"]))
    for cat, c in summary["by_category"].items():
        print("       %-14s %d/%d  %.1f%%" % (cat, c["hit"], c["total"], c["hit_rate"]))
    print("[eval] 缺陷分布:", summary["defect_distribution"])
    print("[eval] 时延 平均 %.1f ms / P95 %.1f ms；Token 平均 %s / %s"
          % (summary["latency_avg_ms"], summary["latency_p95_ms"],
             summary["token_prompt_avg"], summary["token_completion_avg"]))
    print("[eval] 结果已写入 %s 与 %s" % (raw_path.name, sum_path.name))


if __name__ == "__main__":
    main()
