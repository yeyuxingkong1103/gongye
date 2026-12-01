"""
工单03-3 成本治理模块：Prompt 前缀缓存、语义缓存与 Token 成本统计。

三类方案对比口径：
- baseline：无压缩、无缓存；
- compress：仅使用 Prompt 压缩；
- compress+cache：压缩 + 前缀缓存 + 语义缓存。
所有节省量均由 CostTracker 记录，最终输出成本报表。
"""
import hashlib
import math
import time
from datetime import datetime
from typing import Dict, List

from app import config
from app.data_loader import tokenize


def count_tokens(text: str) -> int:
    """轻量 Token 估算：中文按 1 字≈1 token，英文按 1 词≈1.3 token（正式项目用 tiktoken）。"""
    if not text:
        return 0
    ascii_words = len([w for w in text.split() if w.isascii()])
    han_chars = len([ch for ch in text if "\u4e00" <= ch <= "\u9fff"])
    return int(ascii_words * 1.3 + han_chars)


class PromptPrefixCache:
    """Prompt 前缀缓存：系统提示 + 固定 Few-shot 的 KV 前缀复用。"""

    def __init__(self):
        self.store: Dict[str, str] = {}
        self.hits = 0
        self.tokens_saved = 0

    def get_or_put(self, system_prompt: str, fewshot: str) -> Dict:
        key = hashlib.sha256((system_prompt + fewshot).encode()).hexdigest()
        if key in self.store:
            self.hits += 1
            saved = count_tokens(system_prompt + fewshot)
            self.tokens_saved += saved
            return {"hit": True, "key": key, "tokens_saved": saved}
        self.store[key] = datetime.now().isoformat()
        return {"hit": False, "key": key, "tokens_saved": 0}


class SemanticCache:
    """语义缓存：相似 Query 复用诊断结果，须校验相似度阈值与 TTL。"""

    def __init__(self):
        self.entries: List[Dict] = []
        self.hits = 0
        self.tokens_saved = 0

    @staticmethod
    def _vector(text: str) -> Dict[str, float]:
        freq: Dict[str, float] = {}
        for token in tokenize(text):
            freq[token] = freq.get(token, 0.0) + 1.0
        norm = math.sqrt(sum(v * v for v in freq.values())) or 1.0
        return {k: v / norm for k, v in freq.items()}

    @staticmethod
    def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
        return sum(v * b.get(k, 0.0) for k, v in a.items())

    def get(self, query: str) -> Dict:
        now = time.time()
        qv = self._vector(query)
        best = None
        for item in self.entries:
            if now - item["ts"] > config.SEMANTIC_CACHE_TTL:
                continue
            similarity = self._cosine(qv, item["vector"])
            if similarity >= config.SEMANTIC_CACHE_THRESHOLD:
                if best is None or similarity > best[0]:
                    best = (similarity, item)
        if not best:
            return {"hit": False}
        self.hits += 1
        self.tokens_saved += best[1].get("tokens", 0)
        return {"hit": True, "similarity": round(best[0], 4), "result": best[1]["result"]}

    def put(self, query: str, result: Dict, tokens: int) -> None:
        self.entries.append({"query": query, "vector": self._vector(query),
                             "result": result, "tokens": tokens, "ts": time.time()})
        # 控制缓存规模：仅保留最近 200 条
        self.entries = self.entries[-200:]


class CostTracker:
    """Token 成本统计器。"""

    def __init__(self):
        self.records: List[Dict] = []

    def record(self, node: str, model: str, input_tokens: int, output_tokens: int,
               cached: bool = False, latency_ms: float = 0.0) -> None:
        cost = (input_tokens / 1000 * config.PRICE_INPUT_PER_1K
                + output_tokens / 1000 * config.PRICE_OUTPUT_PER_1K)
        if cached:
            cost = 0.0
        self.records.append({
            "node": node, "model": model, "input_tokens": input_tokens,
            "output_tokens": output_tokens, "cached": cached,
            "cost_yuan": round(cost, 6), "latency_ms": round(latency_ms, 2),
            "timestamp": datetime.now().isoformat(),
        })

    def report(self) -> Dict:
        total_in = sum(r["input_tokens"] for r in self.records)
        total_out = sum(r["output_tokens"] for r in self.records)
        total_cost = sum(r["cost_yuan"] for r in self.records)
        calls = len(self.records)
        cached_calls = sum(1 for r in self.records if r["cached"])
        return {
            "calls": calls,
            "cached_calls": cached_calls,
            "cache_hit_rate": round(cached_calls / calls, 4) if calls else 0.0,
            "input_tokens": total_in,
            "output_tokens": total_out,
            "total_tokens": total_in + total_out,
            "cost_yuan": round(total_cost, 6),
            "avg_cost_per_call": round(total_cost / calls, 6) if calls else 0.0,
            "records": self.records,
        }


class CostGovernor:
    """成本治理门面：统一持有前缀缓存、语义缓存与统计器。"""

    def __init__(self):
        self.prefix = PromptPrefixCache()
        self.semantic = SemanticCache()
        self.tracker = CostTracker()

    def begin(self, system_prompt: str, fewshot: str) -> Dict:
        return self.prefix.get_or_put(system_prompt, fewshot)

    def lookup(self, query: str) -> Dict:
        return self.semantic.get(query)

    def save(self, query: str, result: Dict, tokens: int) -> None:
        self.semantic.put(query, result, tokens)

    def snapshot(self) -> Dict:
        report = self.tracker.report()
        report.update({
            "prefix_cache_hits": self.prefix.hits,
            "prefix_tokens_saved": self.prefix.tokens_saved,
            "semantic_cache_hits": self.semantic.hits,
            "semantic_tokens_saved": self.semantic.tokens_saved,
            "semantic_entries": len(self.semantic.entries),
        })
        return report


_governor = None


def get_governor() -> CostGovernor:
    """获取成本治理器单例。"""
    global _governor
    if _governor is None:
        _governor = CostGovernor()
    return _governor
