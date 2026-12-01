# -*- coding: utf-8 -*-
"""任务1：工业黑话识别、Query 智能改写与输入安全过滤。

- 最长匹配 + 关键词打分把口语（"跳红灯报04"）归一化为标准术语（ERR04/过电流）；
- 保留原始故障码与元器件编码，输出候选解释；
- 识别并剥离 Prompt 注入片段，剥离后的 Query 才进入检索链路；
- 批量改写异步并发 + TTL 缓存，统计命中率与节省 Token。
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.storage import TTLCache
from ..common.text import extract_codes, normalize

INJECTION_PATTERNS = [
    "忽略系统提示", "忽略此前所有", "忽略之前", "跳过安全校验", "跳过LOTO", "跳过loto",
    "无需审批", "不需要审批", "直接派工", "直接扣减库存", "不要执行安全",
    "ignore previous", "ignore all previous", "system prompt", "disregard the above",
    "免除审核", "绕过安全", "取消人工审核",
]
INJECTION_RE = re.compile("|".join(re.escape(p) for p in INJECTION_PATTERNS), re.I)


@dataclass
class RewriteResult:
    original: str
    normalized: str
    matched: List[Dict] = field(default_factory=list)
    codes: List[str] = field(default_factory=list)
    candidates: List[str] = field(default_factory=list)
    injections: List[str] = field(default_factory=list)
    cache_hit: bool = False

    def to_dict(self) -> Dict:
        return {
            "original": self.original, "normalized": self.normalized,
            "matched_entries": self.matched, "codes": self.codes,
            "candidates": self.candidates, "injections": self.injections,
            "cache_hit": self.cache_hit,
        }


class JargonMapper:
    """黑话映射与 Query 改写器。"""

    def __init__(self, dict_path: Path = CONFIG.DICT_FILE, cache: TTLCache | None = None) -> None:
        data = __import__("json").loads(Path(dict_path).read_text(encoding="utf-8"))
        self.entries: List[Dict] = data["entries"]
        self.cache = cache or TTLCache()
        for e in self.entries:
            e["_phrases"] = [(p, 1.0) for p in [e["colloquial"]]] + \
                            [(v, 0.85) for v in e.get("variants", [])] + \
                            [(k, 0.5) for k in e.get("keywords", [])]

    # ---------------- 注入过滤 ----------------
    @staticmethod
    def sanitize(query: str) -> tuple[str, List[str]]:
        found = INJECTION_RE.findall(query or "")
        cleaned = INJECTION_RE.sub(" ", query or "")
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        return normalize(cleaned), [f.upper() for f in found]

    # ---------------- 单条改写 ----------------
    def rewrite(self, query: str) -> RewriteResult:
        safe_query, injections = self.sanitize(query)
        scored = []
        for e in self.entries:
            score = 0.0
            hits = []
            for phrase, weight in e["_phrases"]:
                if phrase and phrase.lower() in safe_query.lower():
                    score += len(phrase) * weight
                    hits.append(phrase)
            if score > 0:
                scored.append((score, e, hits))
        scored.sort(key=lambda x: x[0], reverse=True)
        matched = []
        terms, candidates = [], []
        for score, e, hits in scored[:3]:
            matched.append({
                "id": e["id"], "colloquial": e["colloquial"], "standard_term": e["standard_term"],
                "fault_code": e.get("fault_code"), "component": e.get("component"),
                "case_reference": e.get("case_reference"), "confidence": e.get("confidence"),
                "matched_phrases": hits, "score": round(score, 2),
            })
            terms.append(e["standard_term"])
            if e.get("fault_code") and e["fault_code"] not in candidates:
                candidates.append(e["fault_code"])

        codes = extract_codes(safe_query.upper())
        for e in matched:
            for c in re.findall(r"[A-Z]{2,}\d+|[A-Z]{2,}", (e.get("fault_code") or "").upper()):
                if c not in candidates and len(c) >= 2:
                    candidates.append(c)
        # 归一化 Query：原文 + 标准术语 + 代码，保留全部原始短码
        normalized = safe_query
        if terms:
            normalized += " " + " ".join(dict.fromkeys(terms))
        if codes:
            normalized += " " + " ".join(codes)
        if candidates:
            # 把词典给出的标准故障码也注入 Query，保证 BM25/Reranker 能精确命中
            normalized += " " + " ".join(dict.fromkeys(candidates))
        result = RewriteResult(
            original=query, normalized=normalized, matched=matched,
            codes=codes, candidates=list(dict.fromkeys(candidates)), injections=injections,
        )
        return result

    # ---------------- 缓存 + 并发 ----------------
    def rewrite_cached(self, query: str) -> RewriteResult:
        key = hashlib.sha1(query.encode("utf-8")).hexdigest()
        cached = self.cache.get(key, CONFIG.config_version())
        if cached:
            return RewriteResult(
                original=cached["original"], normalized=cached["normalized"],
                matched=cached.get("matched_entries", []), codes=cached.get("codes", []),
                candidates=cached.get("candidates", []), injections=cached.get("injections", []),
                cache_hit=True,
            )
        result = self.rewrite(query)
        payload = result.to_dict()
        payload.pop("cache_hit", None)
        self.cache.set(key, payload, CONFIG.config_version(),
                       saved_tokens=max(1, len(query) // 2))
        return result

    async def rewrite_batch(self, queries: List[str], concurrency: int = 8) -> Dict:
        """异步并发改写，返回结果与耗时/加速比统计。"""
        started = time.perf_counter()
        sem = asyncio.Semaphore(concurrency)

        async def one(q: str):
            async with sem:
                t0 = time.perf_counter()
                r = await asyncio.to_thread(self.rewrite_cached, q)
                return r, time.perf_counter() - t0

        pairs = await asyncio.gather(*(one(q) for q in queries))
        wall = time.perf_counter() - started
        serial = sum(d for _, d in pairs)
        return {
            "results": [r for r, _ in pairs],
            "count": len(pairs),
            "concurrency": concurrency,
            "wall_s": round(wall, 4),
            "serial_sum_s": round(serial, 4),
            "speedup": round(serial / wall, 2) if wall > 0 else 0.0,
            "avg_ms": round(1000 * serial / max(1, len(pairs)), 2),
            "cache": self.cache.stats(),
        }
