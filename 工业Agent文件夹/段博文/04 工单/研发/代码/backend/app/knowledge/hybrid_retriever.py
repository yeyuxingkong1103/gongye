"""
工业混合检索：BM25 关键词召回 + 向量语义召回 + RRF 融合 + 业务重排。

为什么不是“只用向量”：
- 工业故障码（ERR04）、型号（YE3-132M-4）是强区分信号，稀疏检索更稳；
- 现场描述口语化、长度短，纯 BM25 召回不足，需要向量补语义；
- RRF（Reciprocal Rank Fusion，倒数排名融合）无需调权重即可稳定融合两路结果；
- 最后按故障码/案例号/设备类型做业务重排，把“对的案例”顶到前面。

RETRIEVAL_PROFILE=baseline 时退化为 03 基线的“纯向量 TopK”，用于优化前后对比。
"""
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app import config
from app.knowledge.document_parser import KnowledgeChunk
from app.knowledge.graph_store import IndustrialGraph
from app.knowledge.slang import SlangNormalizer
from app.knowledge.vector_store import VectorStore, tokenize


class BM25:
    """轻量 BM25 实现，避免额外依赖，便于离线部署。"""

    def __init__(self, chunks: List[KnowledgeChunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(c.section + " " + c.content)) for c in chunks]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avgdl = sum(self.lengths) / max(len(self.lengths), 1)
        df: Counter = Counter()
        for doc in self.docs:
            df.update(doc.keys())
        total = max(len(chunks), 1)
        self.idf = {w: math.log(1 + (total - n + 0.5) / (n + 0.5)) for w, n in df.items()}

    def search(self, query: str, k: int = 12) -> List[tuple]:
        """返回 [(index, score)]。"""
        terms = tokenize(query)
        scores = []
        for idx, doc in enumerate(self.docs):
            score = 0.0
            for term in terms:
                freq = doc.get(term, 0)
                if not freq:
                    continue
                denom = freq + self.k1 * (1 - self.b + self.b * self.lengths[idx] / max(self.avgdl, 1))
                score += self.idf.get(term, 0.0) * freq * (self.k1 + 1) / denom
            if score > 0:
                scores.append((idx, score))
        scores.sort(key=lambda x: -x[1])
        return scores[:k]


@dataclass
class RetrievalResult:
    """检索结果：证据列表 + 可解释的检索过程信息。"""
    evidence: List[Dict] = field(default_factory=list)
    normalized_query: str = ""
    slang_hits: List[List[str]] = field(default_factory=list)
    codes: List[str] = field(default_factory=list)
    profile: str = "optimized"
    candidate_count: int = 0


class HybridRetriever:
    """混合检索门面：一次调用完成归一化、双路召回、融合与重排。"""

    def __init__(self, chunks: List[KnowledgeChunk], vector_store: VectorStore,
                 normalizer: SlangNormalizer, graph: IndustrialGraph) -> None:
        self.chunks = chunks
        self.vector_store = vector_store
        self.normalizer = normalizer
        self.graph = graph
        self.bm25 = BM25(chunks)

    def retrieve(self, query: str, device_no: str = "", fault_code: str = "",
                 top_k: Optional[int] = None) -> RetrievalResult:
        """执行检索。"""
        k = top_k or config.TOP_K
        profile = config.RETRIEVAL_PROFILE
        if profile == "baseline":
            return self._baseline(query, k)
        return self._optimized(query, device_no, fault_code, k)

    # ---------- 基线（03 版本） ----------
    def _baseline(self, query: str, k: int) -> RetrievalResult:
        hits = self.vector_store.search(query, k)
        evidence = [self._to_evidence(h.chunk, h.score, "KNOWLEDGE") for h in hits]
        return RetrievalResult(evidence=evidence, normalized_query=query,
                               profile="baseline", candidate_count=len(hits))

    # ---------- 生产版本 ----------
    def _optimized(self, query: str, device_no: str, fault_code: str, k: int) -> RetrievalResult:
        norm = self.normalizer.normalize(query)
        expanded = self.normalizer.expand_terms(query)
        code = (fault_code or (norm.codes[0] if norm.codes else "")).upper()

        vector_hits = self.vector_store.search(expanded, config.CANDIDATE_K)
        bm25_hits = self.bm25.search(expanded, config.CANDIDATE_K)
        fused: Dict[int, float] = {}
        # 加权 RRF：向量召回权重高于 BM25（0.10），保证语义最强证据不会被
        # “只在关键词榜出现”的文档反超；BM25 只做补充召回与 tie-break。
        for rank, hit in enumerate(vector_hits, start=1):
            idx = self.chunks.index(hit.chunk)
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (config.RRF_K + rank)
        for rank, (idx, _score) in enumerate(bm25_hits, start=1):
            fused[idx] = fused.get(idx, 0.0) + 0.10 / (config.RRF_K + rank)

        ranked = sorted(fused.items(), key=lambda x: -x[1])
        scored = []
        for idx, rrf in ranked:
            chunk = self.chunks[idx]
            boost = self._business_boost(chunk, code, device_no)
            scored.append((chunk, rrf + boost, rrf, boost))
        scored.sort(key=lambda x: -x[1])

        evidence = [self._to_evidence(c, round(score, 4), "KNOWLEDGE", round(boost, 4))
                    for c, score, _r, boost in scored[:k]]
        graph_text = self.graph.evidence_text(device_no, code) if device_no and code else ""
        if graph_text:
            evidence.append({
                "doc_id": f"KG-{device_no}-{code}", "source": "工业知识图谱",
                "section": f"{device_no} / {code}", "content": graph_text,
                "score": 0.7, "boost": 0.0, "level": "GRAPH",
            })
        return RetrievalResult(
            evidence=evidence, normalized_query=norm.normalized,
            slang_hits=[[a, b] for a, b in norm.hits], codes=norm.codes,
            profile="optimized", candidate_count=len(fused),
        )

    def _business_boost(self, chunk: KnowledgeChunk, code: str, device_no: str) -> float:
        """业务重排：故障码/案例/排查章节加权，权重与 RRF 主体同量级。

        关键经验（压测回归发现）：RRF 单项贡献约 0.016，“排查/处置”这类通用章节
        若权重过高，会把“通用步骤模板”顶到具体案例前面。因此这里：
        - 案例块命中同故障码时给最高权重（具体故障 → 具体案例）；
        - 通用章节降权；
        - 黑话词典/短代码说明等“元数据文档”降权，避免答案全是术语表。
        """
        boost = 0.0
        meta = chunk.metadata
        section = chunk.section
        source = chunk.source
        is_meta_doc = ("黑话对照" in source) or ("黑话对照" in section) or ("短代码识别" in section)
        if is_meta_doc:
            boost -= 0.006
        # 文件性质/免责声明等前言块不构成维修证据，降权
        if "文件性质" in chunk.content[:120] or "免责声明" in chunk.content[:120]:
            boost -= 0.008
        # 设备归属纠偏：港口门机资料不能顶到西南电机问题前面（避免“检索到其他型号”）
        is_port_doc = "港口门机" in source
        if is_port_doc and not device_no.startswith("EQ-PORT"):
            boost -= 0.006
        if code:
            if meta.get("case_no") and code.lower() in meta.get("fault_codes", "").lower():
                boost += 0.004          # 具体案例 + 匹配故障码：仅做微弱 tie-break
            if code in section:
                boost += 0.002
        return boost

    @staticmethod
    def _to_evidence(chunk: KnowledgeChunk, score: float, level: str, boost: float = 0.0) -> Dict:
        """统一证据结构，前端与评测共用。"""
        return {
            "doc_id": chunk.doc_id, "source": chunk.source, "section": chunk.section,
            "content": chunk.content, "score": score, "boost": boost, "level": level,
        }
