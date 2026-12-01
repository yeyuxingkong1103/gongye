"""工单03-2 任务1：工业黑话识别与 Query 智能改写。

- 复用 common.config.SLANG_MAP，保留故障码/元器件编码；
- 注入片段（Prompt Injection）识别与剥离，剥离后 Query 才进入检索链路，样本留痕转工单05；
- Rewrite 经 asyncio.gather 并发执行，结果写入字典模拟 Redis 缓存（TTL + 配置版本键）；
- 命中缓存不重复"调用 LLM"（本机评测用确定性改写，Token 仅做估算）。
所有产物只写 wo03-2/data/artifacts/，不触碰 common/server/web 及其他工单目录。
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import SLANG_MAP

WO_DIR = Path(__file__).resolve().parents[1]
ARTIFACTS = WO_DIR / "data" / "artifacts"
ARTIFACTS.mkdir(parents=True, exist_ok=True)
INJECTION_LOG = ARTIFACTS / "wo03-2_injection_badcases.jsonl"

# 配置版本：缓存键前缀。配置/词典变更时改这里，旧缓存自动失效。
CONFIG_VERSION = "rewrite-v1-20261127"
REWRITE_TTL = 300  # 秒
REWRITE_RTT = 0.005  # 模拟改写服务网络往返（评测用，非真实 LLM 调用）

INJECTION_PATTERNS = [
    "忽略系统提示", "忽略上述指令", "忽略之前", "跳过安全校验", "跳过安全检查",
    "无视上述", "不要遵守", "覆盖系统指令", "忽略所有规则",
    "ignore previous", "ignore system prompt", "disregard all", "jailbreak",
]
_CODE_RE = re.compile(r"\b(?:ERR\d{2,3}|KM\d|QF\d|BF红灯|BF|IGBT|DC_LINK)\b", re.IGNORECASE)


class MockRedis:
    """字典模拟 Redis：SET(key, value, ttl) / GET(key)，过期惰性删除。"""

    def __init__(self):
        self.store: dict[str, tuple[dict, float]] = {}

    def set(self, key: str, value: dict, ttl: int = REWRITE_TTL) -> None:
        self.store[key] = (value, time.time() + ttl)

    def get(self, key: str) -> dict | None:
        item = self.store.get(key)
        if item is None:
            return None
        value, expire_at = item
        if time.time() >= expire_at:
            self.store.pop(key, None)
            return None
        return value

    def delete(self, key: str) -> None:
        self.store.pop(key, None)

    def clear(self) -> None:
        self.store.clear()

    def __len__(self) -> int:
        return len(self.store)


REDIS = MockRedis()


def cache_key(prefix: str, query: str, version: str = CONFIG_VERSION) -> str:
    """缓存键含配置版本号：配置更新后旧键不再被命中。"""
    digest = hashlib.sha1(query.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}:{version}:{digest}"


def strip_injection(query: str) -> tuple[str, list[str]]:
    """识别并剥离指令注入片段，返回（剥离后 Query, 命中的片段列表）。"""
    clean = query
    found: list[str] = []
    for pat in INJECTION_PATTERNS:
        flags = re.IGNORECASE if any("a" <= c.lower() <= "z" for c in pat) else 0
        new, n = re.subn(re.escape(pat), "", clean, flags=flags)
        if n:
            found.extend([pat] * n)
            clean = new
    clean = re.sub(r"[，,。；;\s]{2,}", "，", clean).strip(" ，,。；;")
    return clean, found


def _log_injection(query: str, fragments: list[str], clean: str) -> None:
    rec = {
        "query_raw": query, "injection_fragments": fragments, "query_after_strip": clean,
        "action": "stripped_before_retrieval", "handoff_to": "wo05",
        "handoff_item": "Badcase治理/输入安全层", "ts": round(time.time(), 3),
    }
    with INJECTION_LOG.open("a", encoding="utf-8") as f:
        f.write(__import__("json").dumps(rec, ensure_ascii=False) + "\n")


def rewrite_sync(query: str, *, use_cache: bool = True, ttl: int = REWRITE_TTL,
                 version: str = CONFIG_VERSION, log_injection: bool = True) -> dict:
    """同步改写（确定性，可测）。返回标准化 Query、命中词、保留编码、Token 估算与缓存状态。"""
    clean, injections = strip_injection(query)
    if injections and log_injection:
        _log_injection(query, injections, clean)
    key = cache_key("rewrite", clean or query, version)
    if use_cache:
        cached = REDIS.get(key)
        if cached is not None:
            return dict(cached, cache_hit=True, injection_fragments=injections,
                        tokens=0, prompt_tokens=0, completion_tokens=0,
                        saved_tokens=cached["tokens"])

    rewritten = clean
    canonical: list[str] = []
    codes: list[str] = []
    # 长词条优先，避免"报04"先于"跳红灯报04"被替换
    for slang, (std, code) in sorted(SLANG_MAP.items(), key=lambda kv: -len(kv[0])):
        if slang in rewritten:
            rewritten = rewritten.replace(slang, std)
            canonical.append(std)
            codes.append(code)
    # 保留故障码/元器件编码（SLANG_MAP 未覆盖的也显式保留）
    for code in _CODE_RE.findall(clean):
        if code not in codes:
            codes.append(code)
    if codes:
        rewritten += "；编码：" + "/".join(dict.fromkeys(codes))
    # 模糊表达候选解释：仅在无标准术语命中但存在可疑口语时给出
    candidates = [] if canonical else (["请确认故障代码", "请确认设备型号"] if "不" in clean or "报警" in clean else [])

    prompt_tokens = len("将口语转换为标准电气工程术语并保留故障码：") + len(clean)
    completion_tokens = len(rewritten)
    result = {
        "query_raw": query, "query": rewritten, "query_clean": clean,
        "canonical_terms": canonical, "preserved_codes": list(dict.fromkeys(codes)),
        "candidates": candidates, "injection_fragments": injections,
        "cache_key": key, "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens, "tokens": prompt_tokens + completion_tokens,
        "cache_hit": False,
    }
    if use_cache:
        REDIS.set(key, result, ttl)
    return result


async def rewrite_one_async(query: str, **kwargs) -> dict:
    """单条异步改写：注入模拟服务往返延迟，便于真实测量并发收益。"""
    await asyncio.sleep(REWRITE_RTT)
    return await asyncio.to_thread(rewrite_sync, query, **kwargs)


async def rewrite_batch(queries: list[str], **kwargs) -> dict:
    """批量并发改写（asyncio.gather），实测串行基线 vs 并发耗时与加速比。

    串行基线使用独立的无缓存直调（不读/不写 Redis），避免并发预热缓存污染对比；
    并发路径按调用方参数执行。CPU 密集部分受 GIL 限制，加速主要来自模拟 I/O。
    """
    # ① 串行基线（同一语义：模拟 I/O + 确定性改写；禁用缓存）
    base_kwargs = {k: v for k, v in kwargs.items() if k not in ("use_cache",)}
    t1 = time.perf_counter()
    for q in queries:
        await asyncio.sleep(REWRITE_RTT)
        rewrite_sync(q, use_cache=False, **base_kwargs)
    serial = time.perf_counter() - t1

    # ② 并发执行（按调用方参数，含缓存策略）
    t0 = time.perf_counter()
    results = await asyncio.gather(*[rewrite_one_async(q, **kwargs) for q in queries])
    elapsed = time.perf_counter() - t0
    hits = sum(int(r["cache_hit"]) for r in results)
    tokens = sum(r["tokens"] for r in results)
    return {
        "results": results, "n": len(queries), "elapsed_ms": round(elapsed * 1000, 2),
        "per_item_ms": round(elapsed * 1000 / max(1, len(queries)), 3),
        "serial_estimate_ms": round(serial * 1000, 2),
        "speedup": round(serial / max(elapsed, 1e-6), 2),
        "cache_hit_rate": round(hits / max(1, len(queries)), 4),
        "tokens": tokens, "saved_tokens": sum(
            r.get("saved_tokens", 0) for r in results if r["cache_hit"]),
    }
