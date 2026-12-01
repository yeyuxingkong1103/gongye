# -*- coding: utf-8 -*-
"""BM25 关键词检索：故障码/元器件/物料编码精确匹配加权。"""
import re
from rank_bm25 import BM25Okapi
from .textutil import tokens

EXACT_PATTERNS = [
    re.compile(r"\bERR\s?0?\d{1,2}\b", re.I),
    re.compile(r"\bSP-[A-Z0-9-]{4,}\b", re.I),
    re.compile(r"\b(EQ|QF|KM|FR|BF)[A-Z0-9-]*\b", re.I),
]


def exact_terms(q):
    out = []
    for p in EXACT_PATTERNS:
        out += [m.group(0).upper().replace(" ", "") for m in p.finditer(q)]
    return sorted(set(out))


class BM25Index:
    def __init__(self, chunks):
        self.chunks = chunks
        self.corpus = [tokens((c["text"] + " " + c["meta"].get("doc_name", ""))) for c in chunks]
        self.bm25 = BM25Okapi(self.corpus) if self.corpus else None

    def search(self, query, k=20):
        if not self.bm25:
            return []
        q_tokens = tokens(query)
        scores = list(self.bm25.get_scores(q_tokens))
        # 精确代码保护：完全相等时给 1.5 倍加权
        for term in exact_terms(query):
            for i, c in enumerate(self.chunks):
                if term in c["text"].upper() or term in c["meta"].get("doc_name", "").upper():
                    scores[i] += 1.5
        order = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
        return [{"chunk_id": self.chunks[i]["chunk_id"], "text": self.chunks[i]["text"],
                 "score": float(scores[i]), "meta": self.chunks[i]["meta"], "route": "bm25"} for i in order]
