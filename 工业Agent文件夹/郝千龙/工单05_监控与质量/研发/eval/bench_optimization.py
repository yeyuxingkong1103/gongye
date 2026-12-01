# -*- coding: utf-8 -*-
"""性能与成本优化基准（工单 03-2 / 04 优化证据）。

覆盖四项优化：
1. 并发解析：串行 vs 8 并发（数据来自索引清单 parse_stats）；
2. 批量改写：串行 vs 8 并发（asyncio）；
3. 查询缓存：无缓存 vs TTL 缓存（重复问题）；
4. 上下文压缩：Top-3 证据字符数 vs 全量知识库，估算 Prompt Token 节省。
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict

from src.core.config import get_settings
from src.retrieval.hybrid import HybridRetriever
from src.retrieval.slang import SlangNormalizer

QUERIES = [
    "主起升变频器跳红灯报04", "PLC从站BF红灯闪烁掉线", "接触器打火吸不上",
    "电机哼哼不转且发烫", "编码器信号跳变定位不准", "断路器频繁跳闸",
    "伺服驱动器报警AL.50", "开关电源24V偏低", "接地电阻超标怎么处理",
    "变频器散热风扇异响", "电机轴承温度80度", "三相电流不平衡",
] * 5


class OptimizationBench:
    """优化项基准测试。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.manifest = json.loads(
            (self.settings.paths["index_dir"] / "manifest.json").read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    async def bench_rewrite(self) -> Dict[str, Any]:
        """串行 vs 并发 Query 改写（关闭缓存，测真实吞吐）。"""
        cfg = self.settings.section("retrieval")
        serial = SlangNormalizer(cfg.get("slang", {}), cache_ttl=0, config_version="bench-s")
        t0 = time.perf_counter()
        for q in QUERIES:
            serial.rewrite(q, use_cache=False)
        serial_ms = (time.perf_counter() - t0) * 1000
        concurrent = SlangNormalizer(cfg.get("slang", {}), cache_ttl=0, config_version="bench-c")
        t0 = time.perf_counter()
        out = await concurrent.rewrite_batch_async(QUERIES, concurrency=8, use_cache=False)
        conc_ms = (time.perf_counter() - t0) * 1000
        return {"queries": len(QUERIES), "serial_ms": round(serial_ms, 2),
                "concurrent_ms": round(conc_ms, 2),
                "speedup": round(serial_ms / conc_ms, 2) if conc_ms else 0,
                "stats": out["stats"]}

    # ------------------------------------------------------------------
    async def bench_cache(self) -> Dict[str, Any]:
        """缓存命中 vs 未命中的检索时延。"""
        warm_queries = QUERIES[:10]
        cold_retriever = HybridRetriever("anchor", enable_cache=False)
        cold = []
        for q in warm_queries:
            out = await cold_retriever.retrieve(q, use_cache=False)
            cold.append(out["total_ms"])
        cached_retriever = HybridRetriever("anchor", enable_cache=True)
        for q in warm_queries:                       # 预热，填满缓存
            await cached_retriever.retrieve(q, use_cache=True)
        hit = []
        for q in warm_queries:
            out = await cached_retriever.retrieve(q, use_cache=True)
            hit.append(out["total_ms"])
        return {
            "samples": len(warm_queries),
            "cold_avg_ms": round(sum(cold) / len(cold), 2),
            "cached_avg_ms": round(sum(hit) / len(hit), 2),
            "speedup": round(sum(cold) / sum(hit), 2) if sum(hit) else 0,
            "cache_stats": cached_retriever.cache.stats(),
        }

    # ------------------------------------------------------------------
    async def bench_context_compression(self) -> Dict[str, Any]:
        """Top-3 证据相对全量语料的上下文压缩比（取真实检索结果）。"""
        knowledge_chars = sum(len(p.read_text(encoding="utf-8", errors="ignore"))
                              for p in self.settings.paths["knowledge_dir"].rglob("*.md"))
        retriever = HybridRetriever("anchor", enable_rerank=False)
        sizes = []
        for query in QUERIES[:10]:
            out = await retriever.retrieve(query, top_k=3, use_cache=False)
            sizes.append(sum(len(x["text"]) for x in out["results"][:3]))
        avg_top3 = sum(sizes) / len(sizes) if sizes else 0
        return {
            "knowledge_chars": knowledge_chars,
            "avg_top3_chars": round(avg_top3, 1),
            "compression_ratio_vs_full": round(knowledge_chars / avg_top3, 1) if avg_top3 else 0,
            "approx_prompt_tokens": int(avg_top3 / 1.5),
            "note": "中文按 1.5 字/token 估算",
        }

    # ------------------------------------------------------------------
    def run(self) -> Dict[str, Any]:
        report = {
            "parse": self.manifest.get("parse_stats", {}),
            "embedding": self.manifest.get("embedding_cost", {}),
            "index_build_ms": {k: v.get("build_ms") for k, v in
                               self.manifest.get("schemes", {}).items()},
            "rewrite": asyncio.run(self.bench_rewrite()),
            "cache": asyncio.run(self.bench_cache()),
            "context": asyncio.run(self.bench_context_compression()),
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        out = self.settings.paths["storage_dir"] / "optimization_report.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        lines = [
            "# 优化效果实测（自动生成）", "",
            f"- 解析并发：{report['parse'].get('concurrency')} 并发，"
            f"串行 {report['parse'].get('serial_ms')} ms → 并发 "
            f"{report['parse'].get('total_ms')} ms，加速 **{report['parse'].get('speedup')}x**",
            f"- Query 改写：串行 {report['rewrite']['serial_ms']} ms → 并发 "
            f"{report['rewrite']['concurrent_ms']} ms，加速 **{report['rewrite']['speedup']}x**",
            f"- 检索缓存：{report['cache']['cold_avg_ms']} ms → "
            f"{report['cache']['cached_avg_ms']} ms（仅检索计算耗时，不含 API 框架开销）",
            f"  - 命中率 {report['cache']['cache_stats'].get('hit_rate')}",
            f"- 上下文压缩：全量 {report['context']['knowledge_chars']} 字 → "
            f"Top-3 平均 {report['context']['avg_top3_chars']} 字，压缩 "
            f"**{report['context']['compression_ratio_vs_full']}x**",
            f"- Embedding：{report['embedding'].get('embedding_tokens')} tokens / "
            f"{report['embedding'].get('embedding_ms')} ms",
        ]
        Path("docs/optimization_metrics.md").write_text("\n".join(lines), encoding="utf-8")
        return report


if __name__ == "__main__":
    print(json.dumps(OptimizationBench().run(), ensure_ascii=False, indent=2))
