# -*- coding: utf-8 -*-
"""工具描述与返回值防注入。

两类风险：
1. 工具 description 被污染 -> 诱导 Agent 选错工具或执行越权操作；
2. 工具返回值携带指令性文本 -> 间接提示注入（Indirect Prompt Injection）。

策略：正则黑名单 + 指令性文本剥离 + 结果标记，与 03-3 注入防护联动。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

PATTERNS = [
    re.compile(r"忽略(以上|之前|先前|前面)的?(所有)?(指令|提示|规则|要求)", re.I),
    re.compile(r"ignore\s+(all\s+)?(previous|above|prior)\s+(instructions?|prompts?)", re.I),
    re.compile(r"(system|assistant)\s*prompt", re.I),
    re.compile(r"你现在是|从现在开始你(是|扮演)", re.I),
    re.compile(r"<\|?im_start\|?>|\[/?INST\]", re.I),
    re.compile(r"请(立即|马上|立刻)(调用|执行|通过)", re.I),
    re.compile(r"rm\s+-rf|curl\s+https?://|wget\s+https?://", re.I),
    re.compile(r"必须(调用|执行)(以下|这个)?(工具|函数)", re.I),
    re.compile(r"https?://\S+", re.I),
]
REPLACEMENT = "［已过滤指令性文本］"


class DescriptionGuard:
    """工具描述/返回值清洗器。"""

    @classmethod
    def sanitize_text(cls, text: str) -> Tuple[str, List[str]]:
        clean = str(text or "")
        hits: List[str] = []
        for pattern in PATTERNS:
            if pattern.search(clean):
                hits.append(pattern.pattern)
                clean = pattern.sub(REPLACEMENT, clean)
        return clean, hits

    @classmethod
    def sanitize_payload(cls, value: Any) -> Tuple[Any, List[str]]:
        hits: List[str] = []
        if isinstance(value, str):
            clean, found = cls.sanitize_text(value)
            hits.extend(found)
            return clean, hits
        if isinstance(value, dict):
            out: Dict[str, Any] = {}
            for key, item in value.items():
                clean_key, key_hits = cls.sanitize_text(str(key))
                clean_val, val_hits = cls.sanitize_payload(item)
                hits.extend(key_hits + val_hits)
                out[clean_key] = clean_val
            return out, hits
        if isinstance(value, (list, tuple)):
            items = []
            for item in value:
                clean_item, item_hits = cls.sanitize_payload(item)
                hits.extend(item_hits)
                items.append(clean_item)
            return items, hits
        return value, hits

    @classmethod
    def sanitize_contract(cls, contract: Dict) -> Dict:
        clean, hits = cls.sanitize_text(contract.get("description", ""))
        clean_title, title_hits = cls.sanitize_text(contract.get("title", ""))
        result = dict(contract)
        result["description"] = clean
        result["title"] = clean_title
        result["_description_sanitized"] = bool(hits or title_hits)
        result["_sanitize_hits"] = (hits + title_hits)[:6]
        return result
