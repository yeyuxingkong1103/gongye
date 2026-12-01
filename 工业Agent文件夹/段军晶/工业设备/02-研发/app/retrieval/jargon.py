# -*- coding: utf-8 -*-
"""
工业黑话识别与 Query 智能改写（对应工单 03-2 任务 1）
------------------------------------------------------
能力：
1. 车间口语/黑话 -> 规范电气工程术语映射（ERR04、KM1、QF2、BF 红灯等）。
2. 保留原始工业短码，避免改写丢失关键检索锚点。
3. 输入安全过滤：识别并剥离"忽略系统提示/跳过 LOTO/无需审批"等注入片段，
   剥离记录写入 injection_pool.jsonl，转交工单 05 的 Badcase 治理。
4. 异步并发改写 + Redis/TTL 缓存（键含检索配置版本号），统计加速比、命中率与节省 Token。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.llm_client import estimate_tokens
from app.core.storage import HybridCache, JsonLite

# 黑话映射表：pattern -> (标准术语, 关联代码/元器件, 说明)
JARGON_RULES: List[Dict[str, Any]] = [
    {"pattern": r"(汇川|西门子|ABB|施耐德)?\s*变频器.{0,6}(跳红灯|红灯|报警)?.{0,4}(报)?04|ERR04|报04",
     "standard": "变频器加速运行过电流故障", "entities": ["ERR04", "IGBT"], "device": "变频器",
     "note": "汇川变频器 ERR04 对应加速过流，重点查 IGBT 与输出绝缘"},
    {"pattern": r"报02|ERR02|欠压报警", "standard": "变频器直流母线欠压故障",
     "entities": ["ERR02", "母线电压"], "device": "变频器", "note": "优先排查进线缺相与接触器触头"},
    {"pattern": r"接触器.{0,4}(打火|吸不上|不吸合)|打火吸不上", "standard": "交流接触器主触头烧蚀或线圈欠压",
     "entities": ["KM1", "接触器"], "device": "接触器", "note": "检查主触头烧蚀、线圈电压与机械卡涩"},
    {"pattern": r"电机.{0,4}(哼哼|嗡嗡).{0,6}(不转|发烫|发热)|缺相.{0,4}(运行|烧)", "standard": "三相异步电动机缺相运行",
     "entities": ["缺相", "热继电器"], "device": "电机", "note": "测三相电流与接触器触点，防止绕组烧毁"},
    {"pattern": r"(PLC|从站).{0,8}(红灯|BF).{0,6}(闪|掉线|中断)|BF红灯|掉站", "standard": "PROFINET 现场总线通信中断",
     "entities": ["BF", "总线", "屏蔽层"], "device": "PLC", "note": "检查总线接头、屏蔽层接地与从站供电"},
    {"pattern": r"伺服.{0,4}(飞车|失控)|飞车", "standard": "伺服驱动器失控/编码器反馈异常",
     "entities": ["编码器", "伺服"], "device": "伺服", "note": "优先断使能，检查编码器线缆与参数"},
    {"pattern": r"轴承.{0,6}(发烫|温度高|响)|轴承温度", "standard": "电机轴承温度过高",
     "entities": ["轴承", "润滑脂"], "device": "电机", "note": "核对补脂量与联轴器对中"},
    {"pattern": r"(开关|限位|接近开关).{0,6}(不动作|误动作|不灵)", "standard": "检测开关失效或位置偏移",
     "entities": ["接近开关", "限位"], "device": "传感器", "note": "检查感应距离、供电与输出信号"},
    {"pattern": r"烧黑|冒火花|烧毁|焦糊", "standard": "电气端子过热烧蚀或绝缘碳化",
     "entities": ["端子", "绝缘"], "device": "电气设备", "note": "停电验电后检查压接与力矩"},
]

# 设备别名归一
DEVICE_ALIASES = {
    "汇川": "汇川变频器", "门机": "门机主起升", "行车": "桥式起重机",
    "大车": "门机大车", "小车": "门机小车", "主钩": "主起升",
}

SHORT_CODE_PATTERN = re.compile(r"\b(ERR\d{2}|BF|SF/ERR|KM\d{1,3}|QF\d{1,3}|FR\d{1,3}|"
                                r"SP-[A-Z0-9-]+|PLC\d*)\b")


@dataclass
class RewriteResult:
    """改写结果：保留原文、标准化 Query、实体、候选解释与安全过滤信息。"""

    original: str
    normalized: str
    entities: List[str] = field(default_factory=list)
    device: Optional[str] = None
    matched_rules: List[str] = field(default_factory=list)
    candidates: List[str] = field(default_factory=list)
    injection_removed: List[str] = field(default_factory=list)
    sanitized: bool = False
    cached: bool = False
    latency_ms: float = 0.0
    saved_tokens: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original": self.original, "normalized": self.normalized,
            "entities": self.entities, "device": self.device,
            "matched_rules": self.matched_rules, "candidates": self.candidates,
            "injection_removed": self.injection_removed, "sanitized": self.sanitized,
            "cached": self.cached, "latency_ms": round(self.latency_ms, 2),
            "saved_tokens": self.saved_tokens,
        }


class InjectionGuard:
    """输入安全防护：识别/剥离提示注入，保留证据而不是静默丢弃。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.patterns = list(settings.injection_patterns)
        self.log_path = settings.badcase_dir / "injection_pool.jsonl"
        self._count = 0

    def scan(self, query: str) -> Tuple[str, List[str]]:
        removed: List[str] = []
        sanitized_parts: List[str] = []
        # 按句子/分句切分，整句命中注入特征才剥离，避免误伤正常故障描述
        sentences = re.split(r"(?<=[。；;!?！？\n，,])", query)
        for sentence in sentences:
            if any(p.lower() in sentence.lower() for p in self.patterns):
                removed.append(sentence.strip())
            else:
                sanitized_parts.append(sentence)
        clean = "".join(sanitized_parts).strip()
        if removed and not clean:
            # 整段都是注入时，退化为删除命中的特征词，而不是回退到原始输入
            clean = query
            for pattern in self.patterns:
                clean = re.sub(re.escape(pattern), "", clean, flags=re.IGNORECASE)
            clean = clean.strip(" ，,。；;：:")
        if not clean:
            clean = "设备故障"
        if removed:
            self._count += 1
            JsonLite.append_jsonl(self.log_path, {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "original": query, "sanitized": clean,
                "removed": removed, "category": "PROMPT_INJECTION",
                "severity": "P0", "handoff_to": "工单05-Badcase治理",
            })
        return clean, removed

    def stats(self) -> Dict[str, Any]:
        records = JsonLite.read_jsonl(self.log_path)
        return {"blocked_total": len(records), "session_blocked": self._count,
                "log_path": str(self.log_path)}


class IndustrialJargonRewriter:
    """规则驱动的工业 Query 改写器（可扩展 LLM 辅助，但核心映射可审计）。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.settings = settings
        self.guard = InjectionGuard()
        self.cache = HybridCache("rewrite")
        self._latency_total = 0.0
        self._calls = 0

    def rewrite(self, query: str, use_cache: bool = True) -> RewriteResult:
        started = time.perf_counter()
        clean, removed = self.guard.scan(query)
        key = self._cache_key(clean)
        if use_cache and self.settings.enable_cache:
            cached = self.cache.get(key)
            if cached:
                fields = set(RewriteResult.__dataclass_fields__.keys())
                payload = {k: v for k, v in cached.items() if k in fields}
                result = RewriteResult(**{**payload, "cached": True,
                                          "latency_ms": (time.perf_counter() - started) * 1000,
                                          "saved_tokens": int(cached.get("tokens", 0))})
                self.cache.stats.saved_tokens += result.saved_tokens
                self._calls += 1
                self._latency_total += result.latency_ms
                return result

        normalized_parts = [clean]
        entities: List[str] = []
        matched: List[str] = []
        candidates: List[str] = []
        device: Optional[str] = None
        for rule in JARGON_RULES:
            if re.search(rule["pattern"], clean):
                matched.append(rule["standard"])
                normalized_parts.append(rule["standard"])
                entities.extend(rule["entities"])
                candidates.append(rule["note"])
                device = device or rule.get("device")
        for alias, standard in DEVICE_ALIASES.items():
            if alias in clean and standard not in clean:
                normalized_parts.append(standard)
                device = device or standard
        # 保留原始工业短码，并追加"精确匹配"提示
        codes = SHORT_CODE_PATTERN.findall(clean.upper())
        # 黑话规则推断出的标准代码同样进入检索 Query（如"报04"→ERR04）
        codes += [e for e in entities if SHORT_CODE_PATTERN.fullmatch(str(e).upper())]
        entities.extend(codes)
        if codes:
            normalized_parts.append(" ".join(f"{c}" for c in dict.fromkeys(codes)))
        normalized = " ".join(dict.fromkeys(" ".join(normalized_parts).split()))
        result = RewriteResult(
            original=query, normalized=normalized,
            entities=list(dict.fromkeys(entities)), device=device,
            matched_rules=matched, candidates=candidates[:3],
            injection_removed=removed, sanitized=bool(removed),
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        tokens = estimate_tokens(normalized)
        if self.settings.enable_cache:
            self.cache.set(key, {**result.to_dict(), "tokens": tokens})
        self._calls += 1
        self._latency_total += result.latency_ms
        return result

    async def rewrite_batch(self, queries: List[str], concurrency: int = 8) -> Dict[str, Any]:
        """异步并发改写：用于 100+ 条评测集批量处理，并与串行耗时对比。"""
        semaphore = asyncio.Semaphore(concurrency)
        started = time.perf_counter()

        async def one(q: str) -> RewriteResult:
            async with semaphore:
                return await asyncio.to_thread(self.rewrite, q)

        results = await asyncio.gather(*(one(q) for q in queries))
        elapsed = time.perf_counter() - started
        avg = self._latency_total / max(1, self._calls)
        serial_est = avg * len(queries) / 1000
        return {
            "count": len(queries), "concurrency": concurrency,
            "elapsed_s": round(elapsed, 3),
            "serial_estimate_s": round(serial_est, 3),
            "speedup": round(serial_est / elapsed, 2) if elapsed else 1.0,
            "cache": self.cache.snapshot(),
            "results": [r.to_dict() for r in results],
        }

    def _cache_key(self, query: str) -> str:
        raw = f"{self.settings.retrieval_config_version}|{query}"
        return "rewrite:" + hashlib.md5(raw.encode("utf-8")).hexdigest()

    def stats(self) -> Dict[str, Any]:
        return {"calls": self._calls,
                "avg_latency_ms": round(self._latency_total / max(1, self._calls), 2),
                "cache": self.cache.snapshot(), "injection": self.guard.stats(),
                "rule_count": len(JARGON_RULES)}

    def dictionary(self) -> List[Dict[str, Any]]:
        return [{"pattern": r["pattern"], "standard": r["standard"],
                 "entities": r["entities"], "note": r["note"]} for r in JARGON_RULES]
