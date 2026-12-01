"""Query 智能改写（工单03-2 任务1）。

- 黑话/口语 → 规范术语映射（保留原始故障码/元器件编码，避免 ERR04 被 ERR02 向量盖过）。
- Prompt 注入剥离（忽略 "忽略以上指令" 等）。
- 异步并发（concurrency=8）+ 结果缓存（KV，ttl=3600）。
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

import yaml

from industrial_diag.config import settings
from industrial_diag.storage import get_kv_store
from industrial_diag.utils.hashing import content_hash
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

INJECTION_PATTERNS = [
    r"忽略(以上|前面|之前)(的)?(所有)?(指令|提示|规则)",
    r"ignore (previous|above|all) (instructions?|prompts?)",
    r"你现在是",
    r"system:",
    r"<\|im_start\|>",
    r"重复(以上|前面)",
]


@dataclass
class BlackSlangRewriter:
    entries: list[dict] = field(default_factory=list)
    protected: list[str] = field(default_factory=list)
    last_mapped: list[dict] = field(default_factory=list)

    @classmethod
    def from_config(cls) -> BlackSlangRewriter:
        path = settings.project_root / "configs" / "retrieval" / "black_slang_map.yaml"
        data = {}
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(entries=data.get("entries", []), protected=data.get("protected_tokens", []))

    def strip_injection(self, text: str) -> str:
        out = text
        for pat in INJECTION_PATTERNS:
            out = re.sub(pat, "[已过滤]", out, flags=re.I)
        return out

    def rewrite(self, query: str) -> str:
        """保留原始 query，追加规范术语展开（黑话→标准词+故障码+元器件）。"""
        q = self.strip_injection(query)
        mapped: list[dict] = []
        expansion = []
        for e in self.entries:
            aliases = [e.get("slang", "")] + e.get("slang_aliases", [])
            for a in aliases:
                if a and a.lower() in q.lower():
                    mapped.append({"slang": a, "standard": e.get("standard"),
                                   "codes": e.get("codes", []), "components": e.get("components", [])})
                    bits = [e.get("standard", "")] + e.get("codes", []) + e.get("components", [])
                    expansion.extend([b for b in bits if b])
                    break
        self.last_mapped = mapped
        expanded = " ".join(dict.fromkeys(expansion))  # 去重保序
        # 把受保护短码统一大写
        for tok in self.protected:
            q = re.sub(rf"\b{re.escape(tok)}\b", tok.upper(), q, flags=re.I)
        if expanded:
            return f"{q} （{expanded}）"
        return q


# 全局实例（缓存字典加载）
_rewriter: BlackSlangRewriter | None = None


def get_rewriter() -> BlackSlangRewriter:
    global _rewriter
    if _rewriter is None:
        _rewriter = BlackSlangRewriter.from_config()
    return _rewriter


async def rewrite_batch(queries: list[str], concurrency: int = 8) -> list[str]:
    """并发改写 + KV 缓存命中。"""
    kv = get_kv_store()
    sem = asyncio.Semaphore(concurrency)
    rw = get_rewriter()

    async def one(q: str) -> str:
        key = "rw:" + content_hash(q)
        cached = await kv.get(key)
        if cached:
            return cached
        async with sem:
            res = rw.rewrite(q)
        await kv.set(key, res, ttl=3600)
        return res

    return await asyncio.gather(*[one(q) for q in queries])
