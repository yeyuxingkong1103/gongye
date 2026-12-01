# -*- coding: utf-8 -*-
"""检索内核：意图/元数据路由 + 稠密向量（离线 TF-IDF、生产 BGE）+ BM25 + RRF + 父块聚合。"""
import re
import numpy as np
from collections import defaultdict
from sklearn.feature_extraction.text import TfidfVectorizer
from .textutil import tokens
from .bm25 import BM25Index, exact_terms
from .glossary import normalize

SAFETY_DOC_HINTS = ["红线", "应急预案", "应急演练", "演练复盘", "两票", "作业票", "操作票", "安全培训", "管理制度"]
SAFETY_INTENT_KW = ["触电", "火灾", "灭火", "失电", "跳闸", "试送电", "LOTO", "loto", "挂牌", "上锁",
                    "放电", "两票", "高处", "应急", "红线", "验电", "接地线", "强送", "人身", "急救",
                    "隔离", "停电作业", "带电作业", "安全距离"]

# 重排时剥离的文档名与套话，避免"日点检表"等高频词主导打分
DOC_WORDS = ["日点检表", "周点检表", "故障案例库", "备件安全库存表", "设备台账", "作业票", "操作票",
             "培训大纲", "应急预案", "演练复盘", "保养计划", "管理制度"]
FILLER_PAT = re.compile(r"顺便说下.*?怎么办？?|按哪个案例处理？?|需要换什么件、按什么步骤修？?|怎么排查？?")


def _clean_query(q):
    for w in DOC_WORDS:
        q = q.replace(w, " ")
    return re.sub(r"[\s，。？、；：]", "", FILLER_PAT.sub(" ", q))


def _bigrams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def _lcs(a, b):
    """最长公共子串长度（滚动数组）。"""
    if not a or not b:
        return 0
    memo = [0] * (len(b) + 1)
    best = 0
    for ch in a:
        prev = 0
        for j, c in enumerate(b, 1):
            cur = memo[j]
            if ch == c:
                memo[j] = prev + 1
                best = max(best, memo[j])
            else:
                memo[j] = 0
            prev = cur
    return best


class HeuristicReranker:
    """轻量重排器：RRF 归一 + 字粒度覆盖率 + 最长公共子串，替代 BGE-Reranker 的离线等价实现。
    生产环境可替换为 bge-reranker-base（CrossEncoder），接口保持一致，超时自动降级为不重排。"""

    def __init__(self, w_rrf=0.30, w_cov=0.45, w_lcs=0.25, timeout_ms=80):
        self.w_rrf, self.w_cov, self.w_lcs = w_rrf, w_cov, w_lcs
        self.timeout_ms = timeout_ms
        self.last_latency_ms = 0.0
        self.degraded = False

    def rerank(self, query, cands, k=3):
        import time
        t0 = time.perf_counter()
        q = _clean_query(query)
        qb = _bigrams(q)
        mx = max([c["score"] for c in cands] or [1.0]) or 1.0
        scored = []
        for c in cands:
            cov = len(qb & _bigrams(c["text"])) / max(1, len(qb))
            lcs = _lcs(q, c["text"][:1200]) / max(1, len(q))
            scored.append((self.w_rrf * (c["score"] / mx) + self.w_cov * cov + self.w_lcs * lcs, c))
        self.last_latency_ms = (time.perf_counter() - t0) * 1000
        if self.last_latency_ms > self.timeout_ms:
            self.degraded = True
            return cands[:k]
        scored.sort(key=lambda x: -x[0])
        return [dict(c, rerank_score=round(s, 4), rerank_latency_ms=round(self.last_latency_ms, 2))
                for s, c in scored[:k]]


class DenseIndex:
    """离线稠密检索（字符 2~3 gram TF-IDF）。"""

    def __init__(self, chunks=None):
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3),
                                   max_features=80000, sublinear_tf=True)
        self.mat = None
        self.chunks = chunks or []

    def fit(self, chunks):
        self.chunks = chunks
        self.mat = self.vec.fit_transform([c["text"] for c in chunks])
        return self

    def search(self, query, k=30, subset=None):
        if self.mat is None:
            return []
        q = self.vec.transform([query])
        sim = np.asarray((self.mat @ q.T).todense()).ravel()
        order = np.argsort(-sim)
        out = []
        for i in order:
            c = self.chunks[i]
            if subset is not None and c["chunk_id"] not in subset:
                continue
            out.append({"chunk_id": c["chunk_id"], "text": c["text"], "score": float(sim[i]),
                        "meta": c["meta"], "route": "dense"})
            if len(out) >= k:
                break
        return out


class HybridRetriever:
    """路由 → 双路召回 → RRF 融合 → 父块聚合。"""

    def __init__(self, chunks, use_parent=True, rrf_k=60, reranker=None):
        self.all_chunks = chunks
        self.use_parent = use_parent
        self.rrf_k = rrf_k
        self.by_id = {c["chunk_id"]: c for c in chunks}
        self.reranker = reranker or HeuristicReranker(timeout_ms=200)
        self._build_index(chunks)

    def _build_index(self, chunks):
        self.chunks = chunks
        self.dense = DenseIndex().fit(chunks)
        self.bm25 = BM25Index(chunks)
        self.ids = {c["chunk_id"] for c in chunks}

    def _route(self, query):
        """元数据路由：显式文档名 > 故障短码/案例 > 安全意图 > 全库。"""
        docs = {c["meta"]["doc_name"] for c in self.all_chunks}
        for d in docs:
            title = d.replace(".md", "")
            if title and title in query:
                sub = {c["chunk_id"] for c in self.all_chunks if c["meta"]["doc_name"] == d}
                if len(sub) >= 5:
                    return sub, f"doc:{title}"
        if re.search(r"ERR\s?\d{1,2}|案例\s?\d{1,3}|故障代码|\b(KM|QF|FR|BF|ENC)\d*\b", query, re.I):
            sub = {c["chunk_id"] for c in self.all_chunks if c["meta"]["category"] == "故障库"}
            return sub, "fault_lib"
        if any(k in query for k in SAFETY_INTENT_KW):
            sub = {c["chunk_id"] for c in self.all_chunks
                   if any(h in c["meta"]["doc_name"] for h in SAFETY_DOC_HINTS)}
            if len(sub) >= 5:
                return sub, "safety"
        return None, "all"

    def _fuse(self, query, subset, k=40):
        dense = self.dense.search(query, k, subset)
        bm = self.bm25.search(query, k)
        if subset is not None:
            bm = [r for r in bm if r["chunk_id"] in subset][:k]
        scores = defaultdict(float)
        for rank, r in enumerate(dense):
            scores[r["chunk_id"]] += 1.0 / (self.rrf_k + rank + 1)
        for rank, r in enumerate(bm):
            scores[r["chunk_id"]] += 1.0 / (self.rrf_k + rank + 1)
        for term in exact_terms(query):
            for c in self.chunks:
                if c["chunk_id"] in scores and term in c["text"].upper():
                    scores[c["chunk_id"]] += 0.01
        return sorted(scores.items(), key=lambda kv: -kv[1])

    def search(self, query, k=3, rerank=False):
        qn = normalize(query)
        q2 = query + " " + " ".join(h["term"] for h in qn["slang_hits"])
        subset, route = self._route(query)
        pool = max(20, k) if rerank else k
        if self.use_parent:
            dense = self.dense.search(q2, 60, subset)
            bm = self.bm25.search(q2, 60)
            if subset is not None:
                bm = [r for r in bm if r["chunk_id"] in subset]
            pscore = defaultdict(float)
            for rank, r in enumerate(dense):
                m = r["meta"]
                pid = m.get("parent_id") if m.get("chunk_type") == "child" else r["chunk_id"]
                pscore[pid] += 1.0 / (self.rrf_k + rank + 1)
            for rank, r in enumerate(bm):
                m = r["meta"]
                pid = m.get("parent_id") if m.get("chunk_type") == "child" else r["chunk_id"]
                pscore[pid] += 0.8 / (self.rrf_k + rank + 1)
            for term in exact_terms(query):
                for cid in list(pscore):
                    c = self.by_id.get(cid)
                    if c and term in c["text"].upper():
                        pscore[cid] += 0.12
            take = pool if rerank else k
            order = sorted(pscore, key=lambda p: -pscore[p])[:take]
            recs = [{"chunk_id": pid, "text": self.by_id[pid]["text"], "score": pscore[pid],
                     "meta": self.by_id[pid]["meta"], "route": f"{route}+hybrid"} for pid in order]
            if rerank and recs:
                recs = self.reranker.rerank(query, recs, k)
            return recs
        fused = self._fuse(q2, subset)
        recs = [{"chunk_id": cid, "text": self.by_id[cid]["text"], "score": s,
                 "meta": self.by_id[cid]["meta"], "route": f"{route}+hybrid"} for cid, s in fused[:pool]]
        if rerank and recs:
            recs = self.reranker.rerank(query, recs, k)
        return recs


def evidence_hit(records, ground_truth, strict_doc=True, category=None):
    """评测口径：Top-K 内存在同时满足章节或关键实体≥2 的证据。
    高危应急类允许跨安全文档白名单命中（安全条款在多份制度中冗余发布）。"""
    sec = ground_truth.get("expected_section", "")
    ents = [e for e in ground_truth.get("key_entities", []) if e]
    allow_doc = strict_doc and category != "高危应急"
    for r in records:
        if allow_doc and ground_truth.get("expected_doc") and \
                r["meta"].get("doc_name") != ground_truth["expected_doc"]:
            continue
        txt = r["text"]
        if sec and sec in txt:
            return True
        if ents and sum(1 for e in ents if e in txt) >= max(2, len(ents) - 1):
            return True
    return False
