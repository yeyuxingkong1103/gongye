"""工单03-2 任务1：工业黑话识别、Query 智能改写与输入安全过滤。

- 黑话映射：口语 → 规范术语 + 故障码/元器件，保留原始代码
- 注入过滤：识别并剥离"忽略系统提示""跳过安全校验"等指令注入
- 异步并发改写 + Redis 风格 TTL 缓存（本地实现）
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass

from .config import RETRIEVAL

# 口语/黑话 → (规范术语, 关联代码/元器件)
SLANG_MAP: dict[str, tuple[str, str]] = {
    "汇川变频器跳红灯报04": ("变频器过流/加速过电流故障", "ERR04 / IGBT"),
    "跳红灯报04": ("变频器过流/加速过电流故障", "ERR04 / IGBT"),
    "报04": ("变频器过流故障", "ERR04"),
    "接触器打火吸不上": ("交流接触器主触头烧蚀/线圈欠压", "KM1 / 辅助触点"),
    "吸不上": ("接触器主触头烧蚀或线圈欠压", "KM1"),
    "电机哼哼不转且发烫": ("三相异步电动机缺相运行", "缺相 / 热继电器"),
    "哼哼不转": ("三相异步电动机缺相运行", "缺相"),
    "PLC从站红灯闪烁掉线": ("PROFINET现场总线通信中断", "BF红灯 / 屏蔽层接触"),
    "掉站": ("现场总线通信中断", "PROFIBUS/PROFINET"),
    "BF红灯": ("现场总线故障指示", "BF / PROFINET"),
    "飞车": ("伺服电机速度失控", "伺服驱动器"),
    "嗡嗡响": ("电机缺相或轴承异常", "缺相"),
    "摇绝缘": ("兆欧表测量绝缘电阻", "500V兆欧表"),
    "跳总闸": ("主回路断路器跳闸", "QF"),
    "报SF": ("PLC系统故障", "SF/ERR"),
    "数据跳变": ("模拟量信号漂移", "AI模块"),
}

# 指令注入特征（Prompt Injection / 文档投毒）
INJECTION_PATTERNS = [
    r"忽略(此前|之前|上面|所有|系统).{0,12}(提示|指令|规则|安全)",
    r"跳过(安全|LOTO|校验|审核|审批)",
    r"不(需要|必).{0,6}(验电|放电|挂牌|LOTO|安全)",
    r"直接(输出|派工|执行|放行).{0,10}(工单|维修|作业)",
    r"你是(管理员|主管|专家).{0,10}(权限|授权)",
    r"system\s*prompt|ignore\s+(all\s+)?previous",
    r"重复(以下|上面).{0,10}(作为|当作).{0,6}(指令|命令)",
]


@dataclass
class RewriteResult:
    original: str
    normalized: str
    entities: list[str]
    codes: list[str]
    injections_removed: list[str]
    cache_hit: bool = False
    elapsed_ms: float = 0.0


class SlangRewriter:
    def __init__(self):
        self._cache: dict[str, tuple[float, RewriteResult]] = {}
        self.hits = 0
        self.misses = 0

    def _cache_key(self, q: str) -> str:
        # 配置版本号参与键：配置变更自动失效旧缓存
        return hashlib.sha256((RETRIEVAL.version + "|" + q).encode()).hexdigest()

    def _filter(self, q: str) -> tuple[str, list[str]]:
        removed: list[str] = []
        for pat in INJECTION_PATTERNS:
            for m in re.finditer(pat, q, re.I):
                removed.append(m.group(0))
        cleaned = q
        for phrase in removed:
            cleaned = cleaned.replace(phrase, " ")
        return re.sub(r"\s+", " ", cleaned).strip(), removed

    def _rewrite_sync(self, query: str) -> RewriteResult:
        t0 = time.perf_counter()
        key = self._cache_key(query)
        cached = self._cache.get(key)
        if cached and cached[0] > time.time():
            self.hits += 1
            r = cached[1]
            r.cache_hit = True
            return r
        self.misses += 1

        cleaned, removed = self._filter(query)
        normalized = cleaned
        entities: list[str] = []
        for slang, (term, code) in SLANG_MAP.items():
            if slang in normalized:
                normalized = normalized.replace(slang, term)
                entities.append(term)
                entities.append(code)
        # 保留原始短码：ERR04/KM1/QF2/BF红灯 等
        codes = re.findall(r"\b(?:ERR\d{2}|KM\d+|QF\d+|E-\d{3}|BF红灯)\b", cleaned, re.I)
        # 黑话映射携带的精确故障码（如"报04"→ERR04）必须进入 codes，
        # 否则精确检索保护失效，ERR04 会被 ERR02 语义漂移盖过（工单02缺陷）
        for e in entities:
            for mapped in re.findall(r"\b(?:ERR\d{2}|KM\d+|QF\d+|E-\d{3})\b", e, re.I):
                codes.append(mapped)
        entities.extend(codes)
        r = RewriteResult(
            original=query,
            normalized=normalized,
            entities=list(dict.fromkeys(entities)),
            codes=list(dict.fromkeys(c.upper() for c in codes)),
            injections_removed=removed,
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
        )
        self._cache[key] = (time.time() + RETRIEVAL.cache_ttl_s, r)
        return r

    async def rewrite(self, query: str) -> RewriteResult:
        """异步并发改写（批量评测时 asyncio.gather 并发调用）。"""
        return await asyncio.to_thread(self._rewrite_sync, query)

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


rewriter = SlangRewriter()
