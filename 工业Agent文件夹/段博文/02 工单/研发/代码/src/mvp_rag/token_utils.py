# -*- coding: utf-8 -*-
"""
Token 估算与计时小工具
=====================
MVP 没有真实调用大模型时，也需要展示"Token 消耗"，因此按业界通用口径做估算：
    - 中文：1 个字 ≈ 1 token
    - 英文/数字：4 个字符 ≈ 1 token（按 0.25 计）
该口径与 OpenAI cl100k / Qwen 分词结果误差通常在 ±10% 内，足以做基线对比。
"""
import re
import time
from contextlib import contextmanager

_CJK = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z0-9_]+")


def estimate_tokens(text: str) -> int:
    """估算一段文本的 token 数（中文按字、英文按词换算）。"""
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    latin = sum(len(w) for w in _LATIN.findall(text))
    return int(cjk + latin / 4 + 0.5)


@contextmanager
def timer():
    """计时上下文：with timer() as t: ... ; t['ms'] 为耗时毫秒。"""
    box = {"ms": 0.0}
    start = time.perf_counter()
    try:
        yield box
    finally:
        box["ms"] = round((time.perf_counter() - start) * 1000, 1)
