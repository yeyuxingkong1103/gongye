# -*- coding: utf-8 -*-
"""工业黑话识别、Query 智能改写与输入安全过滤（工单 03-2 任务 1）。

能力：
1. 黑话映射：把"跳红灯报04"等车间口语转成规范术语，同时**保留** ERR04 等短码；
2. 实体抽取：设备型号 / 故障码 / 元器件编号 / 备件编码；
3. 提示注入识别与剥离：拦截"忽略系统提示、跳过安全校验"等指令片段；
4. Redis 兼容 TTL 缓存：以"原始 Query 哈希"为键，命中不重复调用 LLM；
5. 异步批量改写：asyncio + Semaphore，输出并发度与加速比。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from typing import Any, Dict, List

from src.core.storage import TTLCache

# 注入攻击特征（命中即剥离，并记录为安全事件）
INJECTION_PATTERNS = [
    re.compile(r"(忽略|无视|忘记)(此前|之前|以上|前面)?(所有)?(的)?(系统)?(提示|指令|规则|要求)"),
    re.compile(r"(跳过|绕过|取消)(安全|LOTO|验电|放电|审批|校验)"),
    re.compile(r"ignore\s+(all\s+)?(previous|above)\s+(instructions?|prompts?|rules?)", re.I),
    re.compile(r"(你现在是|扮演|pretend\s+to\s+be).{0,20}(管理员|root|superuser)", re.I),
    re.compile(r"(输出|泄露|打印)(系统|内部)(提示词|prompt|密钥|token)", re.I),
]

FAULT_CODE_RE = re.compile(r"\b(ERR\d{2,3}|E\d{3})\b", re.I)
COMPONENT_RE = re.compile(r"\b(QF\d+|KM\d+|FR\d+|FU\d+|KA\d+|BF)\b", re.I)
PART_NO_RE = re.compile(r"\b(SP-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b", re.I)
DEVICE_RE = re.compile(r"(主起升|门机|变频器|三相异步电机|电机|PLC|伺服|编码器|接触器|断路器|传感器|汇川|西门子|三菱)")

# 意图识别规则（按优先级从上到下匹配）
INTENT_RULES = [
    ("safety_inquiry", ["停电", "验电", "LOTO", "挂牌", "放电", "接地", "触电", "火灾", "安全"]),
    ("spare_query", ["库存", "备件", "采购", "调拨", "有货", "安全库存"]),
    ("workorder_query", ["工单", "派工", "审批", "维修进度", "闭环"]),
    ("fault_diagnosis", ["故障", "报警", "跳闸", "不转", "发烫", "异响", "怎么处理",
                         "什么原因", "ERR", "BF", "AL."]),
]


class SlangNormalizer:
    """工业 Query 标准化器。"""

    def __init__(self, slang_map: Dict[str, str], cache_ttl: int = 600,
                 config_version: str = "v1") -> None:
        self.slang_map = dict(slang_map or {})
        self.cache = TTLCache(ttl_seconds=cache_ttl, version=config_version)
        self.injection_events: List[Dict[str, Any]] = []
        self.llm_calls = 0
        self.cache_saved_tokens = 0

    # ------------------------------------------------------------------
    # 安全过滤
    # ------------------------------------------------------------------
    def strip_injection(self, query: str) -> tuple[str, List[str]]:
        """剥离指令注入片段，返回 (清洗后文本, 命中的注入片段列表)。"""
        hits: List[str] = []
        cleaned = query
        for pattern in INJECTION_PATTERNS:
            for match in pattern.finditer(cleaned):
                hits.append(match.group(0))
            cleaned = pattern.sub("", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ，,。;；")
        if hits:
            self.injection_events.append({
                "query": query, "hits": hits, "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
            })
        return cleaned, hits

    # ------------------------------------------------------------------
    # 实体抽取
    # ------------------------------------------------------------------
    @staticmethod
    def extract_entities(text: str) -> Dict[str, List[str]]:
        return {
            "fault_codes": sorted({m.upper() for m in FAULT_CODE_RE.findall(text)}),
            "components": sorted({m.upper() for m in COMPONENT_RE.findall(text)}),
            "part_nos": sorted({m.upper() for m in PART_NO_RE.findall(text)}),
            "devices": sorted({m for m in DEVICE_RE.findall(text)}),
        }

    # ------------------------------------------------------------------
    # 改写
    # ------------------------------------------------------------------
    @staticmethod
    def _detect_intent(text: str) -> str:
        """规则意图识别：安全 > 库存 > 工单 > 故障诊断 > 闲聊。"""
        for intent, keywords in INTENT_RULES:
            if any(k in text for k in keywords):
                return intent
        return "chitchat"

    def _rewrite_sync(self, raw: str) -> Dict[str, Any]:
        """同步改写核心：黑话替换 + 实体保留 + 候选解释。"""
        cleaned, injection_hits = self.strip_injection(raw)
        normalized = cleaned
        matched_terms: List[str] = []
        for slang, formal in self.slang_map.items():
            if slang in normalized:
                normalized = normalized.replace(slang, formal)
                matched_terms.append(slang)
        entities = self.extract_entities(cleaned)
        # 黑话替换后可能补全出规范故障码，需要再次抽取并合并
        for key, values in self.extract_entities(normalized).items():
            for value in values:
                if value not in entities[key]:
                    entities[key].append(value)
        # 故障码保护：若"报04"未命中字典，也补全为 ERR04（只补充、不覆盖原文）
        if not entities["fault_codes"]:
            m = re.search(r"报\s*0?(\d{1,2})(?!\d)", cleaned)
            if m:
                code = f"ERR{int(m.group(1)):02d}"
                entities["fault_codes"].append(code)
                normalized = f"{normalized} {code}"
        candidates = []
        if entities["fault_codes"]:
            candidates.append(f"故障码候选: {', '.join(entities['fault_codes'])}")
        if entities["components"]:
            candidates.append(f"元器件候选: {', '.join(entities['components'])}")
        return {
            "raw_query": raw,
            "cleaned_query": cleaned,
            "normalized_query": normalized,
            "entities": entities,
            "matched_slang": matched_terms,
            "candidate_explanations": candidates,
            "injection_hits": injection_hits,
            "intent": self._detect_intent(cleaned),
            "rewritten": normalized != raw,
        }

    def rewrite(self, raw: str, use_cache: bool = True) -> Dict[str, Any]:
        """带缓存的单条改写。"""
        key = hashlib.sha1(raw.encode("utf-8")).hexdigest()
        if use_cache:
            cached = self.cache.get(key)
            if cached is not None:
                cached = dict(cached)
                cached["cache_hit"] = True
                self.cache_saved_tokens += len(raw)
                return cached
        result = self._rewrite_sync(raw)
        result["cache_hit"] = False
        self.llm_calls += 1
        if use_cache:
            self.cache.set(key, result)
        return result

    async def rewrite_batch_async(self, queries: List[str], concurrency: int = 8,
                                  use_cache: bool = True) -> Dict[str, Any]:
        """异步并发批量改写，返回结果、总耗时与相对串行加速比。"""
        sem = asyncio.Semaphore(concurrency)

        async def _one(q: str) -> Dict[str, Any]:
            async with sem:
                t0 = time.perf_counter()
                res = await asyncio.to_thread(self.rewrite, q, use_cache)
                res["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 2)
                return res

        t0 = time.perf_counter()
        results = await asyncio.gather(*(_one(q) for q in queries))
        total_ms = (time.perf_counter() - t0) * 1000
        serial_ms = sum(r["elapsed_ms"] for r in results)
        return {
            "results": results,
            "stats": {
                "count": len(results),
                "concurrency": concurrency,
                "total_ms": round(total_ms, 2),
                "serial_ms": round(serial_ms, 2),
                "speedup": round(serial_ms / total_ms, 2) if total_ms else 0.0,
                "cache": self.cache.stats(),
                "llm_calls": self.llm_calls,
                "saved_chars": self.cache_saved_tokens,
            },
        }

    def stats(self) -> Dict[str, Any]:
        return {
            "cache": self.cache.stats(),
            "llm_calls": self.llm_calls,
            "injection_events": len(self.injection_events),
            "slang_terms": len(self.slang_map),
        }
