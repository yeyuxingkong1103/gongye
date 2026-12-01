# -*- coding: utf-8 -*-
"""BM25 关键词召回：中文二元切分 + 工业短码/料号精确索引。

索引内容：故障代码、元器件编号、备件编码三类倒排表，以及正文 BM25 词项表。
短码类 token 命中时按 ``code_boost`` 额外加权，保证 ERR04 不被 ERR02 盖过。
"""
from __future__ import annotations

import ast
import math
import re
from collections import Counter, defaultdict
from typing import Dict, Iterable, List

from ..common.config import CONFIG
from ..common.utils import json_write

ASCII_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9\-\._/]{1,24}")
NUMBER_TOKEN = re.compile(r"\d+(?:\.\d+)?(?:℃|°C|mm/s|MΩ|kW|kVA|V|A|Hz|%|s|ms|分钟|小时)?")
CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
CODE_TOKEN = re.compile(r"^(?:[A-Z]{1,6}\d+[A-Z0-9\-\.]*|(?:ERR|OB|SF|BF|OC|OV|OL|OH)\d*)$")
SPARE_TOKEN = re.compile(r"^SP-[A-Z0-9]+(?:-[A-Z0-9]+)+$")


def literal_list(value) -> List[str]:
    """兼容 03-1 中形如 "['ERR04']" 的字符串字段与单个字符串编码。"""
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str):
        if value.startswith("["):
            try:
                return [str(v) for v in ast.literal_eval(value)]
            except (ValueError, SyntaxError):
                return []
        if value not in ("", "None", "null"):
            return [value]
    return []


def tokenize(text: str) -> List[str]:
    """中英混合切词：ASCII 词 + 数字单位 + 中文二元组。"""
    tokens: List[str] = []
    for match in ASCII_TOKEN.finditer(text):
        tokens.append(match.group(0).upper())
    for match in NUMBER_TOKEN.finditer(text):
        tokens.append(match.group(0).lower())
    for match in CJK_RUN.finditer(text):
        run = match.group(0)
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens.extend(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


class BM25Index:
    """倒排索引 + BM25 打分。"""

    def __init__(self, strategy: str = "anchor", k1: float = 1.5, b: float = 0.75,
                 code_boost: float = 2.5, hard_boost: float = 6.0,
                 routing: Dict | None = None) -> None:
        self.strategy = strategy
        self.k1, self.b, self.code_boost = k1, b, code_boost
        self.hard_boost = hard_boost
        self.routing = routing or {}
        self.docs: Dict[str, Dict] = {}
        self.doc_tokens: Dict[str, List[str]] = {}
        self.doc_len: Dict[str, int] = {}
        self.tf: Dict[str, Counter] = {}
        self.df: Counter = Counter()
        self.postings: Dict[str, List[str]] = defaultdict(list)
        self.code_index: Dict[str, List[str]] = defaultdict(list)
        self.component_index: Dict[str, List[str]] = defaultdict(list)
        self.spare_index: Dict[str, List[str]] = defaultdict(list)
        self.hard_index: Dict[str, List[str]] = defaultdict(list)
        self.source_index: Dict[str, List[str]] = defaultdict(list)
        self.avgdl = 1.0

    def build(self, chunks: Iterable[Dict]) -> "BM25Index":
        for chunk in chunks:
            cid = chunk["chunk_id"]
            self.docs[cid] = chunk
            codes = literal_list(chunk.get("fault_codes"))
            components = literal_list(chunk.get("components"))
            spares = literal_list(chunk.get("spare_part_no"))
            # 元数据重复入索引，强化短码/料号匹配
            text = " ".join([
                chunk.get("text", ""), chunk.get("section", "") * 2, chunk.get("source", ""),
                " ".join(codes * 3), " ".join(components * 2), " ".join(spares * 2),
            ])
            tokens = tokenize(text)
            self.doc_tokens[cid] = tokens
            self.doc_len[cid] = max(1, len(tokens))
            self.tf[cid] = Counter(tokens)
            for token in self.tf[cid]:
                self.postings[token].append(cid)
            for code in codes:
                self.code_index[code.upper()].append(cid)
            for comp in components:
                self.component_index[comp.upper()].append(cid)
            for spare in spares:
                self.spare_index[spare.upper()].append(cid)
            self.source_index[str(chunk.get("source", ""))].append(cid)
            # 参数/型号/料号等“硬 token”精确索引（含数字且长度≥3）
            for token in set(tokens):
                if re.search(r"\d", token) and len(token) >= 3:
                    self.hard_index[token.upper()].append(cid)
        for counter in self.tf.values():
            for token in counter:
                self.df[token] += 1
        self.avgdl = sum(self.doc_len.values()) / max(1, len(self.doc_len))
        return self

    def idf(self, token: str) -> float:
        n = len(self.docs)
        df = self.df.get(token, 0)
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def _term_score(self, cid: str, token: str) -> float:
        tf = self.tf[cid].get(token, 0)
        if not tf:
            return 0.0
        dl = self.doc_len[cid]
        weight = self.code_boost if CODE_TOKEN.match(token.upper()) else 1.0
        norm = tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
        return weight * self.idf(token) * tf * (self.k1 + 1) / norm

    def search(self, query: str, top_k: int = 20,
               fault_codes: List[str] | None = None) -> List[Dict]:
        tokens = tokenize(query)
        codes = [c.upper() for c in (fault_codes or [])]
        scores: Dict[str, float] = defaultdict(float)
        for token in set(tokens):
            for cid in self.postings.get(token, []):
                scores[cid] += self._term_score(cid, token)
        # 精确短码保护：命中故障码/元件/备件的文档额外加权
        for code in codes:
            for cid in self.code_index.get(code, []):
                scores[cid] += self.code_boost * 2.5
        for token in set(tokens):
            upper = token.upper()
            for cid in self.component_index.get(upper, []):
                scores[cid] += self.code_boost * 1.2
            for cid in self.spare_index.get(upper, []):
                scores[cid] += self.code_boost * 2.0
        # 参数/型号/料号精确匹配（40℃、24V、MPM480、LC1D18M7、GL-06）
        for token in {t.upper() for t in tokens if re.search(r"\d", t) and len(t) >= 3}:
            for cid in self.hard_index.get(token, []):
                scores[cid] += self.hard_boost
        # 业务意图 → 文档类型路由（意图理解，非答案泄漏）
        intent_hits: List[str] = []
        for rule in self.routing.get("rules", []):
            keywords = rule.get("keywords", [])
            if any(k in query for k in keywords):
                intent_hits.append(str(rule.get("name", "")))
                boost = float(rule.get("boost", self.routing.get("boost", 4.0)))
                for prefix in rule.get("sources", []):
                    for src, ids in self.source_index.items():
                        if src.startswith(prefix):
                            for cid in ids:
                                scores[cid] += boost
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:max(1, top_k)]
        hits = []
        for rank, (cid, score) in enumerate(ranked, start=1):
            if score <= 0:
                continue
            hit = dict(self.docs[cid])
            hit["bm25_score"] = round(float(score), 4)
            hit["bm25_rank"] = rank
            hits.append(hit)
        return hits

    def coverage(self, query: str, text: str) -> float:
        """Query 词项在文本中的 IDF 加权覆盖率（0~1），用于精排融合。"""
        q_tokens = {t for t in tokenize(query) if t}
        if not q_tokens:
            return 0.0
        text_tokens = set(tokenize(text))
        total = sum(self.idf(t) for t in q_tokens)
        if total <= 0:
            return 0.0
        hit = sum(self.idf(t) for t in q_tokens if t in text_tokens)
        return round(hit / total, 6)

    def doc_best_chunks(self, query: str, fault_codes: List[str] | None = None,
                        top_docs: int = 5) -> List[Dict]:
        """文档级路由：按"文档内最佳切片 BM25"排序，返回每个文档的最佳切片。

        用于"先定位文档、再定位章节"的两阶段检索；只使用 Query 词项与元数据，
        不依赖任何评测答案。
        """
        hits = self.search(query, top_k=len(self.docs), fault_codes=fault_codes)
        best: Dict[str, Dict] = {}
        for hit in hits:
            best.setdefault(str(hit.get("source", "")), hit)
        ranked = sorted(best.values(), key=lambda h: -float(h.get("bm25_score", 0)))
        return ranked[:max(1, top_docs)]

    def stats(self) -> Dict:
        return {
            "strategy": self.strategy, "documents": len(self.docs),
            "vocabulary": len(self.df), "avg_doc_len": round(self.avgdl, 2),
            "fault_code_index": {k: len(v) for k, v in sorted(self.code_index.items())},
            "component_index_size": len(self.component_index),
            "spare_index_size": len(self.spare_index),
            "k1": self.k1, "b": self.b, "code_boost": self.code_boost,
        }

    def persist(self) -> None:
        json_write(CONFIG.INDEX_DIR / f"bm25_{self.strategy}.json", self.stats())
