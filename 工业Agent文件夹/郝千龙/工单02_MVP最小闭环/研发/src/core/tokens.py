# -*- coding: utf-8 -*-
"""Token 估算工具（离线、零依赖）。

用途：在没有在线 LLM / tiktoken 的环境下，为成本报表与多 Agent 上下文
消耗提供**可复现的近似口径**。估算规则对外公开，避免把估算值伪装成
模型计费真实值：

* 1 个 CJK 汉字 ≈ 1 token（Qwen/GLM 系分词器对汉字的经验值）；
* 1 个英文/数字词 ≈ 1.3 token；
* 标点、符号按 0.02 token/字符 计。

对应工单：03-3 任务 6（Token 统计）与任务 7（成本治理）。
"""

from __future__ import annotations

import json
import re
from typing import Any

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[A-Za-z0-9_.:/%\-]+")
_ENC = None


def _tiktoken_encoder():
    """惰性加载 cl100k_base；离线不可用时返回 None，自动退回启发式估算。"""
    global _ENC
    if _ENC is None:
        try:
            import tiktoken
            _ENC = tiktoken.get_encoding("cl100k_base")
        except Exception:                                # noqa: BLE001
            _ENC = False
    return _ENC or None


def count_tokens(text: str) -> int:
    """优先用 tiktoken 精确计数，失败时退回 ``estimate_tokens``。"""
    if not text:
        return 0
    encoder = _tiktoken_encoder()
    if encoder is not None:
        try:
            return len(encoder.encode(text))
        except Exception:                                # noqa: BLE001
            pass
    return estimate_tokens(text)


def estimate_tokens(text: str) -> int:
    """估算一段文本的 token 数（启发式口径，供无 tiktoken 环境使用）。"""
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    words = len(_WORD.findall(text))
    symbols = max(0, len(text) - cjk - sum(len(w) for w in _WORD.findall(text)))
    return int(cjk + words * 1.3 + symbols * 0.02) + 1


def estimate_obj_tokens(obj: Any) -> int:
    """估算任意可 JSON 序列化对象的 token 数。"""
    if obj is None:
        return 0
    if isinstance(obj, str):
        return count_tokens(obj)
    try:
        text = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = str(obj)
    return count_tokens(text)


def cost_of(tokens: int, price_per_k: float) -> float:
    """按"元 / 千 token"单价换算成本（保留 6 位小数）。"""
    return round(tokens / 1000.0 * price_per_k, 6)
