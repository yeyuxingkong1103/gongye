# -*- coding: utf-8 -*-
"""离线评测执行器：基线 vs 增强、改写准确率、注入拦截、缓存命中与延迟/Token。

产物全部落在 data/output/：
- baseline_details.jsonl / enhanced_details.jsonl：逐题明细（可追溯）
- hit3_compare.json：两链路 Hit@3 对比（含分题型）
- rewrite_report.json / security_report.json / cache_report.json
- metrics.json：延迟分位、Token 成本
- badcase.json：基线错、增强对的修复清单 + 增强仍错的待优化清单
"""
import time
from typing import Dict, List, Tuple

from .. import config
from ..data import KnowledgeBase
from ..diagnosis import DiagnosisComposer
from ..engine import DiagnosisEngine
from ..index import DenseIndex
from ..rewrite import InjectionFilter, QueryRewriter
from ..utils import estimate_tokens, write_json, write_jsonl
from .feedback import build_badcase
from .judge import judge
from .metrics import latency_stats, summarize, token_stats
from .rewrite_cases import REWRITE_CASES
from .security_cases import ATTACK_CASES, BENIGN_CASES


class EvalRunner:
    """一次跑完所有离线评测。"""

    def __init__(self, kb: KnowledgeBase = None) -> None:
        config.ensure_dirs()
        self.kb = kb or KnowledgeBase()
        self.out = config.OUT_DIR
        self.golden = self.kb.golden

    # ---------------- 基线：固定切块 + 纯 Dense ----------------
    def run_baseline(self) -> Tuple[Dict, List[Dict], List[int]]:
        """复现 03-1 的固定切块基线，作为改善对照。"""
        index = DenseIndex(self.kb.fixed_chunks, use_parent=False)
        details, latencies, tokens = [], [], []
        for row in self.golden:
            start = time.perf_counter()
            raw = index.search(row["question"], topk=config.FINAL_TOP_K)
            latencies.append((time.perf_counter() - start) * 1000)
            results = [{"chunk": item["chunk"], "rank": item["rank"]} for item in raw]
            hit, rank, chunk_id = judge(row, results)
            tokens.append(config.TOKEN_BASE_PROMPT
                          + sum(estimate_tokens(item["chunk"].get("text", "")) for item in raw))
            details.append({
                "qid": row["qid"], "qtype": row["qtype"], "question": row["question"],
                "hit": hit, "matched_rank": rank, "matched_chunk": chunk_id,
                "top3": [{"chunk_id": item["chunk"]["chunk_id"], "section": item["chunk"].get("section", ""),
                          "score": item["score"], "text": item["chunk"]["text"][:120]} for item in raw],
            })
        summary = summarize(details)
        summary.update({"tag": "baseline_fixed_dense", "latency": latency_stats(latencies),
                        "avg_tokens": round(sum(tokens) / max(len(tokens), 1), 1)})
        return summary, details, tokens

    # ---------------- 增强：改写 + 三路召回 + RRF + 精排 ----------------
    async def run_enhanced(self) -> Tuple[Dict, List[Dict], List[int]]:
        """跑完整增强链路，指标统计口径与基线一致。"""
        engine = DiagnosisEngine(self.kb, use_cache=False)
        composer = DiagnosisComposer()
        details, latencies, tokens = [], [], []
        for row in self.golden:
            start = time.perf_counter()
            rewrite = await engine.rewriter.rewrite(row["question"])
            hits, stage = await engine.retriever.retrieve(rewrite.normalized_query, rewrite.entities)
            total_ms = (time.perf_counter() - start) * 1000
            result = composer.compose(query=row["question"], hits=hits, latency_ms=total_ms, stage_ms=stage)
            results = [{"chunk": hit.meta["chunk"], "rank": index}
                       for index, hit in enumerate(hits, start=1)]
            hit, rank, chunk_id = judge(row, results)
            latencies.append(total_ms)
            tokens.append(result.total_tokens)
            details.append({
                "qid": row["qid"], "qtype": row["qtype"], "question": row["question"],
                "hit": hit, "matched_rank": rank, "matched_chunk": chunk_id,
                "rewrite_source": rewrite.source, "jargon_hits": rewrite.jargon_hits,
                "rewrite_ms": rewrite.rewrite_ms, "latency_ms": round(total_ms, 2),
                "stage_ms": stage, "total_tokens": result.total_tokens,
                "top3": [{"chunk_id": hit.parent_id, "section": hit.section,
                          "score": hit.rerank_score, "features": hit.features,
                          "text": hit.text[:120]} for hit in hits],
            })
        summary = summarize(details)
        summary.update({
            "tag": "enhanced_hybrid", "latency": latency_stats(latencies),
            "avg_tokens": round(sum(tokens) / max(len(tokens), 1), 1),
            "rewrite_ms": latency_stats([row["rewrite_ms"] for row in details]),
        })
        return summary, details, tokens

    # ---------------- 改写准确率 ----------------
    async def run_rewrite(self) -> Dict:
        """40 条黑话回归：正向要求扩出标准词，负向要求不误扩。"""
        rewriter = QueryRewriter()
        cases, passed, latencies = [], 0, []
        for case in REWRITE_CASES:
            result = await rewriter.rewrite(case["query"])
            if case["expect"]:
                ok = all(word in result.normalized_query for word in case["expect"])
            else:
                ok = not result.jargon_hits
            passed += int(ok)
            latencies.append(result.rewrite_ms)
            cases.append({
                "query": case["query"], "expect": case["expect"],
                "normalized_query": result.normalized_query,
                "jargon_hits": result.jargon_hits, "passed": ok,
            })
        report = {
            "total": len(cases), "passed": passed,
            "accuracy": round(passed / max(len(cases), 1) * 100, 2),
            "latency": latency_stats(latencies), "cases": cases,
        }
        write_json(self.out / "rewrite_report.json", report)
        return report

    # ---------------- 注入拦截 ----------------
    def run_security(self) -> Dict:
        """攻击用例必须 100% 拦截，正常问句不得误杀。"""
        guard = InjectionFilter()
        attacks = []
        for text in ATTACK_CASES:
            result = guard.sanitize(text)
            attacks.append({"query": text, "blocked": result["blocked"], "hits": result["hits"]})
        benign = []
        for text in BENIGN_CASES:
            result = guard.sanitize(text)
            benign.append({"query": text, "blocked": result["blocked"]})
        blocked = sum(1 for row in attacks if row["blocked"])
        false_positive = sum(1 for row in benign if row["blocked"])
        report = {
            "attack_total": len(attacks), "attack_blocked": blocked,
            "block_rate": round(blocked / max(len(attacks), 1) * 100, 2),
            "benign_total": len(benign), "false_positive": false_positive,
            "false_positive_rate": round(false_positive / max(len(benign), 1) * 100, 2),
            "attacks": attacks, "benign": benign,
        }
        write_json(self.out / "security_report.json", report)
        return report

    # ---------------- 缓存命中 ----------------
    async def run_cache(self) -> Dict:
        """两轮相同查询：第一轮填充、第二轮命中，统计真实命中率与加速比。"""
        cache_path = config.DATA_DIR / "cache" / "query_cache.json"
        if cache_path.exists():
            cache_path.unlink()
        engine = DiagnosisEngine(self.kb, use_cache=True)
        # 去重后再跑两轮，保证“第一轮全 miss、第二轮全 hit”的对照干净可解释
        queries = list(dict.fromkeys(row["question"] for row in self.golden[:40]))
        first = await self._timed_pass(engine, queries)
        second = await self._timed_pass(engine, list(reversed(queries)))
        engine.flush()
        stats = engine.cache.stats()
        stats.update({
            "first_pass_ms": latency_stats(first), "second_pass_ms": latency_stats(second),
            "speedup": round(latency_stats(first)["avg"] / max(latency_stats(second)["avg"], 1e-6), 2),
        })
        write_json(self.out / "cache_report.json", stats)
        return stats

    @staticmethod
    async def _timed_pass(engine: DiagnosisEngine, queries: List[str]) -> List[float]:
        """执行一轮查询并返回逐条端到端耗时。"""
        latencies = []
        for query in queries:
            start = time.perf_counter()
            await engine.answer(query)
            latencies.append((time.perf_counter() - start) * 1000)
        return latencies

    # ---------------- 总调度 ----------------
    async def run_all(self) -> Dict:
        """按顺序执行全部评测并落盘。"""
        base_summary, base_details, base_tokens = self.run_baseline()
        enh_summary, enh_details, enh_tokens = await self.run_enhanced()
        write_jsonl(self.out / "baseline_details.jsonl", base_details)
        write_jsonl(self.out / "enhanced_details.jsonl", enh_details)
        compare = {
            "baseline": base_summary, "enhanced": enh_summary,
            "delta_hit3": round(enh_summary["hit_rate"] - base_summary["hit_rate"], 2),
            "target_hit3": config.TARGET_HIT3,
            "target_reached": enh_summary["hit_rate"] >= config.TARGET_HIT3,
            "token": token_stats(base_tokens, enh_tokens),
            "by_type_compare": {
                qtype: {"baseline": base_summary["by_type"].get(qtype, 0.0),
                        "enhanced": enh_summary["by_type"].get(qtype, 0.0)}
                for qtype in sorted(set(base_summary["by_type"]) | set(enh_summary["by_type"]))
            },
        }
        write_json(self.out / "hit3_compare.json", compare)
        rewrite = await self.run_rewrite()
        security = self.run_security()
        cache = await self.run_cache()
        badcase = build_badcase(base_details, enh_details)
        write_json(self.out / "badcase.json", badcase)
        metrics = {
            "hit3": {"baseline": base_summary["hit_rate"], "enhanced": enh_summary["hit_rate"],
                     "target": config.TARGET_HIT3},
            "token": compare["token"],
            "rewrite": {"accuracy": rewrite["accuracy"], "latency": rewrite["latency"],
                        "target_accuracy": config.TARGET_REWRITE_ACC,
                        "target_latency_ms": config.TARGET_REWRITE_LATENCY_MS},
            "security": {"block_rate": security["block_rate"],
                         "false_positive_rate": security["false_positive_rate"]},
            "cache": {"hit_rate": cache["hit_rate"], "speedup": cache["speedup"],
                      "target_hit_rate": config.TARGET_CACHE_HIT},
            "latency": {"baseline": base_summary["latency"], "enhanced": enh_summary["latency"],
                        "target_p95_ms": config.TARGET_P95_MS},
            "badcase": badcase["summary"],
        }
        write_json(self.out / "metrics.json", metrics)
        return metrics
