"""BM25 稀疏检索（工单03-2 任务2）。

中文友好分词（汉字 unigram + 英文/数字 token），对受保护短码（故障码/元器件/备件编码）
精确匹配加权（exact_code_boost=5.0），防止 ERR04 被 ERR02 盖过。
"""
from __future__ import annotations

import re

from rank_bm25 import BM25Okapi

CODE_RE = re.compile(r"\b(ERR\d{2}|SF|BF|F\d{5}|A\.\d{3}|KM\d+|QF\d+|FR\d+|SP-[A-Z0-9-]+|FF\d+R\d+KE\d|IGBT)\b", re.I)


def _tokenize(text: str) -> list[str]:
    toks: list[str] = []
    # 英文/数字 token
    for m in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]*", text):
        toks.append(m.lower())
    # 汉字 unigram（兼顾中文无空格）
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            toks.append(ch)
    return toks


def _query_codes(query: str) -> list[str]:
    return [m.group(0).upper() for m in CODE_RE.finditer(query)]


class BM25Retriever:
    def __init__(self, chunks: list[dict], exact_code_boost: float = 5.0) -> None:
        self.chunks = chunks
        self.exact_code_boost = exact_code_boost
        self._tok = [_tokenize(c.get("text", "")) for c in chunks]
        self.bm25 = BM25Okapi(self._tok)

    def search(self, query: str, top_k: int = 20) -> list[dict]:
        qtok = _tokenize(query)
        if not qtok:
            return []
        scores = self.bm25.get_scores(qtok)
        qcodes = set(_query_codes(query))
        if qcodes:
            for i, c in enumerate(self.chunks):
                ccodes = set(c.get("fault_codes", []) + c.get("components", []) + c.get("spares", []))
                if qcodes & ccodes:
                    scores[i] *= self.exact_code_boost
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
        return [{"chunk": self.chunks[i], "score": float(scores[i])} for i in order if scores[i] > 0]
