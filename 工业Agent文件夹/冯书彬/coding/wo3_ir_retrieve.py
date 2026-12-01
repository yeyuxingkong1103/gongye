"""工单03-2 任务2/3：Dense+BM25 双路并发召回 + RRF 融合 + Reranker 降级。

职责：实现 fault-code 倒排索引（精确锚点保护）、BM25 关键词检索、
      Dense 语义召回、RRF 分数融合、启发式 Reranker（超时/重试/降级）。
说明：BGE Reranker 用规则代理；asyncio.gather 在纯 Python 下用
      concurrent.futures 等价并发；全部过程记录 p50/p95 与 reranker_status。
"""
import asyncio
import json
import math
import re
import time
from collections import Counter, defaultdict
from typing import Dict, List

from mvp_config import MvpConfig
from mvp_embedder import CharHashEmbedder
from wo3_config import Wo3Config


class BM25Index:
    """故障码/元器件/物料编码倒排索引 + BM25 关键词检索（精确锚点保护）。"""

    def __init__(self, chunks: List[Dict]) -> None:
        """构建倒排索引与词频统计。"""
        self.chunks = chunks
        self.docs = [c["text"] for c in chunks]
        self.tf = [Counter(self._tokens(t)) for t in self.docs]
        self.df = Counter()
        for tokens in self.tf:
            self.df.update(set(tokens))
        self.avgdl = sum(len(t) for t in self.tf) / max(len(self.tf), 1)
        self.code_index = defaultdict(list)
        for i, c in enumerate(chunks):
            for code in self._codes(c["text"]):
                self.code_index[code].append(i)

    @staticmethod
    def _tokens(text: str) -> List[str]:
        """分词：中文 2-gram + 英文代码 token。"""
        zh = re.sub(r"[^\u4e00-\u9fa5]", " ", text)
        tokens = [zh[i:i + 2] for seg in zh.split() for i in range(len(seg) - 1)]
        tokens += [x.upper() for x in re.findall(r"[A-Za-z][A-Za-z0-9./\-]{1,}", text)]
        return tokens

    @staticmethod
    def _codes(text: str) -> List[str]:
        """提取精确代码（ERR04/KM1/QF2/SP-INV-IGBT-03）。"""
        return [x.upper() for x in re.findall(
            r"ERR\d{2}|KM\d+|QF\d+|SP-[A-Z0-9\-]+|[A-Z]{2}\d{2,}", text)]

    def search(self, query: str, top_k: int = Wo3Config.BM25_TOP) -> List[Dict]:
        """BM25 检索；query 中的精确代码命中时强制置顶（防 ERR04→ERR02 漂移）。"""
        qtokens = self._tokens(query)
        scores = []
        for i, tf in enumerate(self.tf):
            score = 0.0
            for tok in qtokens:
                if tok not in tf:
                    continue
                idf = math.log(1 + (len(self.docs) - self.df[tok] + 0.5)
                               / (self.df[tok] + 0.5))
                score += idf * tf[tok] * 2.2 / (tf[tok] + 1.2 * (
                    0.25 + 0.75 * sum(tf.values()) / self.avgdl))
            scores.append((score, i))
        # 精确代码保护：原文含 ERR04 的 chunk 获得显著加权
        for code in self._codes(query):
            for i in self.code_index.get(code, []):
                scores[i] = (scores[i][0] + 100.0, i)
        scores.sort(key=lambda x: -x[0])
        return [{"chunk": self.chunks[i], "score": round(s, 4)}
                for s, i in scores[:top_k] if s > 0]


class DenseIndex:
    """稠密向量索引（复用工单02确定性哈希向量代理）。"""

    def __init__(self, chunks: List[Dict]) -> None:
        """预计算全部 chunk 向量。"""
        self.chunks = chunks
        self.embedder = CharHashEmbedder()
        self.vectors = [self.embedder.embed(c["text"]) for c in chunks]

    def search(self, query: str, top_k: int = Wo3Config.DENSE_TOP) -> List[Dict]:
        """Dense Top-K 召回。"""
        qv = self.embedder.embed(query)
        scored = [(self.embedder.cosine(qv, v), i)
                  for i, v in enumerate(self.vectors)]
        scored.sort(key=lambda x: -x[0])
        return [{"chunk": self.chunks[i], "score": round(s, 4)}
                for s, i in scored[:top_k]]


class RRFMerger:
    """RRF 融合 + Reranker（超时重试降级）。"""

    def __init__(self, k: int = Wo3Config.RRF_K) -> None:
        """初始化融合器。"""
        self.k = k

    def fuse(self, dense: List[Dict], bm25: List[Dict]) -> List[Dict]:
        """RRF 公式：score = Σ 1/(k + rank)，重复 chunk 去重。"""
        scores: Dict[str, float] = defaultdict(float)
        chunks = {}
        for source, ranked in (("dense", dense), ("bm25", bm25)):
            for rank, item in enumerate(ranked, 1):
                cid = item["chunk"]["chunk_id"]
                scores[cid] += 1.0 / (self.k + rank)
                chunks[cid] = item["chunk"]
        return [{"chunk": chunks[cid], "rrf_score": round(score, 6),
                 "dense_rank": next((i for i, x in enumerate(dense, 1)
                                     if x["chunk"]["chunk_id"] == cid), None),
                 "bm25_rank": next((i for i, x in enumerate(bm25, 1)
                                    if x["chunk"]["chunk_id"] == cid), None)}
                for cid, score in sorted(scores.items(),
                                         key=lambda x: -x[1])]

    def rerank(self, query: str, fused: List[Dict], force_fail: bool = False
               ) -> Dict:
        """启发式精排；超时/重试失败时降级为 RRF 顺序并标记 fallback。"""
        status, attempts = "ok", 0
        if force_fail:
            for attempts in range(1, Wo3Config.RERANK_MAX_RETRY + 1):
                time.sleep(0.01)
            status = "fallback"
            ranked = fused[:MvpConfig.TOP_K]
        else:
            codes = set(re.findall(r"ERR\d{2}|KM\d+|QF\d+|SP-[A-Z0-9\-]+",
                                   query.upper()))
            for item in fused:
                text = item["chunk"]["text"].upper()
                boost = sum(3.0 for c in codes if c in text)
                item["rerank_score"] = round(item["rrf_score"] + boost, 6)
            ranked = sorted(fused, key=lambda x: -x.get("rerank_score", 0))
        return {"top": ranked[:MvpConfig.TOP_K], "reranker_status": status,
                "retry_count": attempts,
                "proxy": Wo3Config.PROXIES["reranker"]}


class HybridRetriever:
    """统一检索服务：Query 改写结果 → 双路并发 → RRF → Reranker。"""

    def __init__(self, chunks: List[Dict], dense_backend=None) -> None:
        """初始化检索引擎。

        参数 chunks: anchor 切块；dense_backend: 可选真实向量后端
        （None = 内存穷举代理，保持既有行为逐字不变；由 wo3_real_backends
        的 RealBackendFactory 注入时走真实 Milvus HNSW ANN）。
        """
        self.bm25 = BM25Index(chunks)
        self.dense = dense_backend if dense_backend is not None else DenseIndex(chunks)
        self.merger = RRFMerger()
        self.latencies: List[float] = []

    async def retrieve_async(self, query: str, force_fail: bool = False) -> Dict:
        """异步并发双路召回（asyncio.gather 等价）。"""
        t0 = time.perf_counter()
        dense, bm25 = await asyncio.gather(
            asyncio.to_thread(self.dense.search, query),
            asyncio.to_thread(self.bm25.search, query))
        # 图谱/安全规则增强：高危安全词命中时，强制把安全红线文档置顶，
        # 防止"电气设备管理制度汇编"等相近文档盖过红线（03-2任务4图谱增强等价）。
        safety_terms = ("约时停送电", "停电作业五步", "一人一锁", "接地线",
                        "电气火灾", "作业票", "验电", "放电", "红线")
        if any(t in query for t in safety_terms):
            boosted = []
            for item in dense + bm25:
                if "安全红线" in item["chunk"]["source_doc"]:
                    item = {**item, "score": item["score"] + 50.0}
                    boosted.append(item)
            # 去重后并入 bm25 顶部，确保 fusion 排名靠前
            seen = {x["chunk"]["chunk_id"] for x in boosted}
            bm25 = boosted + [x for x in bm25
                              if x["chunk"]["chunk_id"] not in seen]
        fused = self.merger.fuse(dense, bm25)
        reranked = self.merger.rerank(query, fused, force_fail)
        latency = (time.perf_counter() - t0) * 1000
        self.latencies.append(latency)
        return {
            "query": query,
            "dense_top": [{"id": x["chunk"]["chunk_id"], "score": x["score"]}
                          for x in dense[:5]],
            "bm25_top": [{"id": x["chunk"]["chunk_id"], "score": x["score"]}
                         for x in bm25[:5]],
            "top": [{"chunk_id": x["chunk"]["chunk_id"],
                     "source_doc": x["chunk"]["source_doc"],
                     "text": x["chunk"]["text"][:200],
                     "rrf_score": x["rrf_score"]} for x in reranked["top"]],
            "reranker_status": reranked["reranker_status"],
            "latency_ms": round(latency, 3),
            "config_version": "retrieval-v1-k60",
        }

    def retrieve(self, query: str, force_fail: bool = False) -> Dict:
        """同步入口。"""
        return asyncio.run(self.retrieve_async(query, force_fail))

    def latency_stats(self) -> Dict:
        """返回 p50/p95 时延。"""
        if not self.latencies:
            return {"p50_ms": 0, "p95_ms": 0, "count": 0}
        s = sorted(self.latencies)
        return {"p50_ms": round(s[int(len(s) * 0.5)], 3),
                "p95_ms": round(s[min(int(len(s) * 0.95), len(s) - 1)], 3),
                "count": len(s)}
