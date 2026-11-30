#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 任务1 —— 工业黑话识别与 Query 智能改写。
职责：黑话映射、实体抽取、模糊表达候选解释、注入剥离、异步并发改写、
      Redis(TTL) 缓存与命中率/Token 节省统计。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：LLM 改写环节为确定性演示替身（可复现），不伪装真实大模型。
=============================================================================
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mock_stores import CacheStats, DeterministicEmbedding, MockRedis


@dataclass
class RewriteResult:
    """单条改写结果：标准 Query、抽取实体、候选解释、注入片段、成本信息。"""
    raw_query: str
    standard_query: str
    entities: dict[str, list[str]] = field(default_factory=dict)
    candidates: list[str] = field(default_factory=list)
    injections: list[str] = field(default_factory=list)
    cache_hit: bool = False
    token_cost: int = 0
    latency_ms: float = 0.0


class SlangRewriter:
    """工业黑话改写器：映射字典驱动 + 缓存 + 并发 + 安全注入过滤。

    典型用法：
        rw = SlangRewriter("slang_dict.json")
        result = rw.rewrite("主起升汇川变频器跳红灯报04，设备启动不了")
        results = asyncio.run(rw.rewrite_batch_async([...]))
    """

    # 故障码 / 元器件 / 设备型号 的抽取正则
    CODE_RE = re.compile(r"\b(ERR\d{2}|KM\d|QF\d|BF|HD\d{3,4})\b", re.I)
    LLM_COST_TOKENS = 180          # 一次 LLM 改写的估算 token 成本（演示标定）

    def __init__(self, dict_path: str | Path,
                 cache: MockRedis | None = None,
                 llm_delay_ms: float = 3.0) -> None:
        self.dict_path = Path(dict_path)
        with self.dict_path.open(encoding="utf-8") as f:
            self.dict_data: dict[str, Any] = json.load(f)
        self.version: str = self.dict_data.get("version", "1.0.0")
        self.mappings: list[dict[str, Any]] = self.dict_data.get("mappings", [])
        self.injection_patterns: list[str] = self.dict_data.get("injection_patterns", [])
        self.cache = cache or MockRedis()
        self.llm_delay_ms = llm_delay_ms
        self.stats = CacheStats()

    # ------------------------------------------------------------------
    def detect_injection(self, query: str) -> tuple[str, list[str]]:
        """识别并剥离指令注入片段，返回(净化后Query, 注入片段列表)。

        剥离后的 Query 才进入检索链路；注入样本交工单05作 Badcase 治理。
        """
        clean, found = query, []
        for pat in self.injection_patterns:
            if pat in clean:
                found.append(pat)
                clean = clean.replace(pat, "")
        # 剥离后清理残留标点，避免污染后续检索 Query
        clean = re.sub(r"[，,。；;、]+", " ", clean).strip()
        return clean, found

    # ------------------------------------------------------------------
    def extract_entities(self, query: str) -> dict[str, list[str]]:
        """抽取设备型号、故障代码、元器件编号三类实体（去重保留原顺序）。"""
        found = self.CODE_RE.findall(query)
        codes = [x.upper() for x in found if x.upper().startswith("ERR")]
        comps = [x.upper() for x in found
                 if re.fullmatch(r"(KM|QF)\d+|BF", x, re.I)]
        devices = [x.upper() for x in found if x.upper().startswith("HD")]
        for m in self.mappings:
            if m.get("raw") in query:
                codes += m.get("fault_codes", [])
                comps += m.get("components", [])
                if m.get("device"):
                    devices.append(m["device"])
        uniq = lambda xs: list(dict.fromkeys(xs))
        return {"fault_codes": uniq(codes), "components": uniq(comps),
                "devices": uniq(devices)}

    # ------------------------------------------------------------------
    def _overlap(self, a: str, b: str) -> float:
        """计算字符级覆盖率，用于模糊表达候选解释排序。"""
        ca, cb = set(a), set(b)
        return len(ca & cb) / max(len(ca), 1)

    def _candidates(self, query: str) -> list[str]:
        """为模糊表达生成候选标准解释（Top-2 映射 + 置信分数）。"""
        scored = [(self._overlap(query, m["raw"]), m) for m in self.mappings]
        scored = [(s, m) for s, m in scored if s >= 0.25]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [f"{m['standard']}(置信{s:.2f})" for s, m in scored[:2]]

    # ------------------------------------------------------------------
    def _cache_key(self, raw_query: str) -> str:
        """缓存键 = 原始Query哈希 + 字典版本，字典升级后旧缓存自动失效。"""
        h = hashlib.md5(raw_query.encode("utf-8")).hexdigest()
        return f"slang:v:{self.version}:{h}"

    # ------------------------------------------------------------------
    async def rewrite_one(self, raw_query: str) -> RewriteResult:
        """改写单条 Query：查缓存 → 映射 → 实体抽取 → 候选 → 写缓存。"""
        t0 = time.perf_counter()
        clean, injections = self.detect_injection(raw_query)
        key = self._cache_key(clean)
        cached = self.cache.get(key)
        if cached is not None:
            res = RewriteResult(**cached)
            res.cache_hit = True
            # 关键：缓存命中跳过 LLM 改写，本轮改写 Token 成本记为 0
            res.token_cost = 0
            res.latency_ms = (time.perf_counter() - t0) * 1000
            self.stats.token_saved += self.LLM_COST_TOKENS
            self.stats.calls_bypassed += 1
            return res

        # 模拟 LLM 改写耗时（异步可并发）；真实环境替换为 await llm.ainvoke()
        await asyncio.sleep(self.llm_delay_ms / 1000)
        standard = clean
        candidates: list[str] = []
        for m in self.mappings:
            raw = m.get("raw", "")
            if raw and raw in clean:
                standard = clean.replace(raw, m["standard"])
                break
        else:
            candidates = self._candidates(clean)
        entities = self.extract_entities(clean)
        # 保留原始故障码与元器件编号，防止标准化过程丢失关键标识
        tail = " ".join(entities["fault_codes"] + entities["components"])
        if tail and tail not in standard:
            standard = f"{standard} {tail}"
        data = {"raw_query": raw_query, "standard_query": standard,
                "entities": entities, "candidates": candidates,
                "injections": injections, "cache_hit": False,
                "token_cost": self.LLM_COST_TOKENS, "latency_ms": 0.0}
        self.cache.set(key, data, ttl=3600)
        self.stats.token_cost += self.LLM_COST_TOKENS
        res = RewriteResult(**data)
        res.latency_ms = (time.perf_counter() - t0) * 1000
        return res

    def rewrite(self, raw_query: str) -> RewriteResult:
        """同步入口：便于在非异步环境直接调用。"""
        return asyncio.run(self.rewrite_one(raw_query))

    # ------------------------------------------------------------------
    async def rewrite_batch_async(self, queries: list[str],
                                  concurrency: int = 16) -> list[RewriteResult]:
        """异步并发改写批量 Query（100+ 金测集），统计加速比。"""
        sem = asyncio.Semaphore(concurrency)
        async def _one(q: str) -> RewriteResult:
            async with sem:
                return await self.rewrite_one(q)
        return await asyncio.gather(*(_one(q) for q in queries))

    # ------------------------------------------------------------------
    def speedup_report(self, queries: list[str]) -> dict[str, Any]:
        """对比串行/并发总耗时与加速比；两轮均清缓存，确保加速来自并发而非命中。"""
        self.cache.invalidate_prefix("slang:")
        t0 = time.perf_counter()
        for q in queries:
            asyncio.run(self.rewrite_one(q))
        serial = time.perf_counter() - t0
        # 关键：并发轮同样清空缓存，否则命中缓存会把加速比虚高为缓存收益
        self.cache.invalidate_prefix("slang:")
        self.cache.reset_stats()
        t0 = time.perf_counter()
        asyncio.run(self.rewrite_batch_async(queries))
        parallel = time.perf_counter() - t0
        # 再跑一轮测量真实缓存命中率与 Token 节省
        self.cache.reset_stats()
        before = self.stats.token_saved
        asyncio.run(self.rewrite_batch_async(queries))
        return {"count": len(queries), "serial_sec": round(serial, 4),
                "parallel_sec": round(parallel, 4),
                "speedup": round(serial / max(parallel, 1e-6), 2),
                "cache_hit_rate": round(self.cache.hit_rate(), 4),
                "token_saved": self.stats.token_saved - before}
