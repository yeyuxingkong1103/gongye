# -*- coding: utf-8 -*-
"""中文/工业文本处理工具：分词、短码抽取、归一化。"""
from __future__ import annotations

import re
from typing import List, Set

try:
    import jieba

    jieba.setLogLevel(20)
    _HAS_JIEBA = True
except Exception:  # pragma: no cover
    _HAS_JIEBA = False

# 工业短码：ERR04 / OC / BF / SF / KM1 / QF2 / FR1 / SB1 / U1 / SP-XXX / OB86
CODE_RE = re.compile(
    r"(?:ERR|OB|SF|BF|OC|OL|OH)[-:]?\d{0,4}\b|"
    r"\b(?:KM|QF|FR|SB|KA|KT|QS|FU|HL|U|M|T)\d{1,3}\b|"
    r"\bSP-[A-Z0-9-]{3,}\b|"
    r"\bEQ-[A-Z0-9-]{3,}\b"
)
FAULT_CODE_RE = re.compile(r"(?:ERR|OB|SF|BF|OC|OL|OH)[-:]?\d{0,4}", re.I)


def tokenize(text: str) -> List[str]:
    """检索用分词：中文 jieba 搜索模式，英文/数字保留，短码整体保留。"""
    text = (text or "").lower()
    codes = [c.lower() for c in CODE_RE.findall(text)]
    if _HAS_JIEBA:
        words = [w.strip() for w in jieba.lcut_for_search(text) if w.strip()]
    else:  # 离线兜底：按字符二元组切分
        words = [text[i:i + 2] for i in range(max(0, len(text) - 1))]
    words = [w for w in words if len(w) > 1 or w.isalnum()]
    return words + codes * 2  # 短码重复计入，提升精确匹配权重


def extract_codes(text: str) -> List[str]:
    """抽取查询中的工业短码（去重保序）。"""
    seen: Set[str] = set()
    out: List[str] = []
    for m in CODE_RE.findall((text or "").upper()):
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def extract_fault_code(text: str) -> str:
    m = FAULT_CODE_RE.search((text or "").upper())
    return m.group(0).replace(":", "").replace("-", "") if m else ""


def normalize(text: str) -> str:
    """归一化：全角转半角、去多余空白、英文大写。"""
    text = (text or "").strip()
    table = {ord(c): ord(c) - 0xFEE0 for c in "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
             "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ０１２３４５６７８９"}
    text = text.translate(table)
    text = re.sub(r"[ \t\u3000]+", " ", text)
    return text


def contains_any(text: str, keywords: List[str]) -> bool:
    return any(k and k in text for k in keywords)
