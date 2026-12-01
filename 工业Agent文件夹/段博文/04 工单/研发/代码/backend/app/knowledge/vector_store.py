"""
向量检索层：生产可用 Milvus，离线自动降级为本地 TF-IDF 索引。

设计考虑：
- 工厂车间断网时不能因为连不上 Milvus 就整机不可用，因此采用“探测失败即降级”；
- 离线实现不依赖 scikit-learn/scipy，仅用标准库 + numpy，避免重型依赖与版本冲突；
- 使用 jieba 分词 + 中文二元组 + 英文/型号整词，对“ERR04”“YE3-132M-4”等短代码保持可检索；
- 每条结果保留来源文件与章节，满足“证据可溯源”。
"""
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List, Optional

from app import config
from app.knowledge.document_parser import KnowledgeChunk

logger = logging.getLogger(__name__)


def tokenize(text: str) -> List[str]:
    """中英文混合分词：英文/型号整词 + jieba 词 + 中文二元组。"""
    text = text.lower()
    ascii_tokens = re.findall(r"[a-z0-9][a-z0-9\-_.]*", text)
    try:
        import jieba  # type: ignore
        words = [w.strip() for w in jieba.cut(re.sub(r"[^\u4e00-\u9fa5a-z0-9]", " ", text))
                 if len(w.strip()) > 0]
    except Exception:
        words = []
    han = re.sub(r"[^\u4e00-\u9fa5]", "", text)
    bigrams = [han[i:i + 2] for i in range(max(0, len(han) - 1))]
    return ascii_tokens + words + bigrams


@dataclass
class VectorHit:
    """向量检索命中：chunk + 余弦相似度。"""
    chunk: KnowledgeChunk
    score: float


class TfidfIndex:
    """本地 TF-IDF 索引（纯 Python 稀疏向量，无需 sklearn）。"""

    def __init__(self, chunks: List[KnowledgeChunk]) -> None:
        self.chunks = chunks
        self.backend = "tfidf"
        docs = [Counter(tokenize(c.section + "\n" + c.content)) for c in chunks]
        df: Counter = Counter()
        for doc in docs:
            df.update(doc.keys())
        total = max(len(chunks), 1)
        self.idf: Dict[str, float] = {t: math.log((total + 1) / (n + 1)) + 1.0 for t, n in df.items()}
        self.vectors: List[Dict[str, float]] = [self._vectorize(doc) for doc in docs]
        self.norms: List[float] = [math.sqrt(sum(v * v for v in vec.values())) or 1.0
                                   for vec in self.vectors]

    def _vectorize(self, counts: Counter) -> Dict[str, float]:
        """词频 × 逆文档频率。"""
        return {term: (1 + math.log(freq)) * self.idf.get(term, 1.0)
                for term, freq in counts.items()}

    def search(self, query: str, k: int = 6) -> List[VectorHit]:
        """余弦相似度检索（稀疏点积）。"""
        q = self._vectorize(Counter(tokenize(query)))
        qnorm = math.sqrt(sum(v * v for v in q.values())) or 1.0
        scored = []
        for idx, vec in enumerate(self.vectors):
            dot = sum(weight * vec.get(term, 0.0) for term, weight in q.items())
            if dot > 0:
                scored.append((idx, dot / (qnorm * self.norms[idx])))
        scored.sort(key=lambda x: -x[1])
        return [VectorHit(self.chunks[i], float(s)) for i, s in scored[:k]]


class MilvusIndex:
    """Milvus 索引（生产环境）。连接失败由 VectorStore 捕获并降级。"""

    COLLECTION = "industrial_kb"

    def __init__(self, chunks: List[KnowledgeChunk], uri: str) -> None:
        from pymilvus import Collection, connections  # type: ignore
        connections.connect(alias="default", uri=uri, timeout=3)
        self.collection = Collection(self.COLLECTION)
        self.collection.load()
        self.chunks = {c.doc_id: c for c in chunks}
        self.backend = "milvus"

    def search(self, query: str, k: int = 6) -> List[VectorHit]:
        """Milvus 检索：向量由内网 embedding 服务生成。"""
        from app.llm.client import LocalEmbedder
        vector = LocalEmbedder().embed(query)
        result = self.collection.search([vector], "embedding", {"metric_type": "IP"}, limit=k,
                                        output_fields=["doc_id"])
        hits: List[VectorHit] = []
        for item in result[0]:
            chunk = self.chunks.get(item.entity.get("doc_id"))
            if chunk:
                hits.append(VectorHit(chunk, float(item.score)))
        return hits


class VectorStore:
    """向量存储门面：优先 Milvus，失败降级本地索引，并暴露 backend 供审计。"""

    def __init__(self, chunks: List[KnowledgeChunk]) -> None:
        self.chunks = chunks
        self.index = None
        self.fallback_reason = ""
        self.backend = "none"

    def build(self) -> "VectorStore":
        """构建索引：按配置尝试 Milvus，再降级 TF-IDF。"""
        if config.VECTOR_BACKEND in ("auto", "milvus"):
            try:
                self.index = MilvusIndex(self.chunks, config.MILVUS_URI)
                self.backend = "milvus"
                logger.info("向量索引：Milvus 已连接（%s）", config.MILVUS_URI)
                return self
            except Exception as exc:  # 连接/集合/依赖任一失败都降级
                self.fallback_reason = f"Milvus 不可用：{exc}"
                logger.warning(self.fallback_reason)
        self.index = TfidfIndex(self.chunks)
        self.backend = "tfidf"
        logger.info("向量索引：本地 TF-IDF 已构建，%d 个分块", len(self.chunks))
        return self

    def search(self, query: str, k: Optional[int] = None) -> List[VectorHit]:
        """检索入口。"""
        if self.index is None:
            raise RuntimeError("向量索引尚未构建，请先调用 build()")
        return self.index.search(query, k or config.TOP_K)

    def stats(self) -> dict:
        """索引统计，供 /api/v1/meta 与监控面板。"""
        return {"backend": self.backend, "chunks": len(self.chunks), "fallback": self.fallback_reason}
