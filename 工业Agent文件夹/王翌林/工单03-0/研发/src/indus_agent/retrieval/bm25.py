# -*- coding: utf-8 -*-
"""任务2：BM25 关键词检索（含工业短码倒排与权重提升）。

针对 ERR04 / KM1 / QF2 / SP-xxx 等精确查询：
- 倒排索引对短码单独加权（默认 3x），避免被通用语义淹没；
- 故障代码、元器件编号、备件编码在索引阶段重复写入，提升精确召回。
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Dict, List

from ..common.config import CONFIG
from ..common.text import tokenize

CODE_TOKEN_RE = re.compile(r"^(?:ERR\d{2}|OC|OV|SF|BF|F\d{5}|A\.\d{3}|OB\d{2}|SP-[A-Z0-9-]+|"
                           r"(?:KM|QF|FR|SB|KA|KT|QS|FU|HL|U|M|T)\d{1,3})$", re.I)


@dataclass
class BM25Hit:
    chunk_id: str
    score: float
    payload: Dict

    def to_dict(self) -> Dict:
        return {"chunk_id": self.chunk_id, "score": round(self.score, 6),
                "doc_id": self.payload.get("doc_id"), "section": self.payload.get("section"),
                "text": self.payload.get("text", "")[:200]}


class BM25Index:
    """Okapi BM25 实现，无第三方依赖。"""

    def __init__(self, k1: float = 1.5, b: float = 0.75, code_boost: float = CONFIG.BM25_CODE_BOOST) -> None:
        self.k1 = k1
        self.b = b
        self.code_boost = code_boost
        self.chunks: List[Dict] = []
        self.tf: List[Counter] = []
        self.doc_len: List[int] = []
        self.avg_len: float = 0.0
        self.inverted: Dict[str, Dict[int, int]] = defaultdict(dict)
        self.df: Counter = Counter()
        self.idf: Dict[str, float] = {}

    def build(self, chunks: List[Dict]) -> "BM25Index":
        self.chunks = list(chunks)
        self.tf, self.doc_len = [], []
        self.inverted, self.df = defaultdict(dict), Counter()
        for idx, c in enumerate(self.chunks):
            tokens = tokenize(self._index_text(c))
            counter = Counter(tokens)
            self.tf.append(counter)
            self.doc_len.append(len(tokens))
            for term, freq in counter.items():
                self.inverted[term][idx] = freq
                self.df[term] += 1
        total = sum(self.doc_len) or 1
        self.avg_len = total / max(1, len(self.doc_len))
        n = len(self.chunks)
        self.idf = {
            t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in self.df.items()
        }
        return self

    @staticmethod
    def _index_text(c: Dict) -> str:
        meta = " ".join([
            c.get("section", ""), c.get("category", ""),
            " ".join(c.get("fault_codes", []) or []),
            " ".join(c.get("components", []) or []),
            " ".join(c.get("spares", []) or []),
        ])
        body = c.get("text", "")
        # 短码在正文中出现时重复加权
        codes = re.findall(r"ERR\d{2}|SP-[A-Z0-9-]+|\b(?:KM|QF|FR|SB)\d{1,3}\b", body.upper())
        return f"{meta} {body} {' '.join(codes * 3)}"

    def search(self, query: str, top_k: int = CONFIG.BM25_TOP_K) -> List[BM25Hit]:
        tokens = tokenize(query)
        q_codes = {t.upper() for t in tokens if CODE_TOKEN_RE.match(t)}
        scores: Dict[int, float] = defaultdict(float)
        for term in tokens:
            if term not in self.inverted:
                continue
            idf = self.idf.get(term, 0.0)
            for idx, freq in self.inverted[term].items():
                dl = self.doc_len[idx] or 1
                denom = freq + self.k1 * (1 - self.b + self.b * dl / self.avg_len)
                score = idf * freq * (self.k1 + 1) / denom
                if term.upper() in q_codes:
                    score *= self.code_boost
                scores[idx] += score
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
        return [BM25Hit(chunk_id=self.chunks[i]["chunk_id"], score=s, payload=self.chunks[i])
                for i, s in ranked]
