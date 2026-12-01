"""真实故障案例解析、BM25、字符向量与 RRF 混合检索。"""
from __future__ import annotations

import hashlib
import math
import re
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FaultCase:
    """一个案例对应一个可追溯知识单元，字段直接来自原始 Markdown。"""

    case_id: str
    title: str
    category: str
    content: str
    source: str
    symptom: str = ""
    inspection: str = ""
    root_cause: str = ""
    solution: str = ""
    prevention: str = ""
    terms: Counter = field(default_factory=Counter)
    vector: list[float] = field(default_factory=list)

    def summary(self) -> dict:
        """列表接口只返回摘要，避免一次传输全部案例原文。"""
        return {"case_id": self.case_id, "title": self.title, "category": self.category, "source": self.source, "symptom": self.symptom}


class TTLCache:
    """有界 TTL LRU；键包含知识版本，知识重载后旧缓存自然失效。"""

    def __init__(self, capacity: int = 256, ttl_seconds: float = 300) -> None:
        self.capacity = capacity
        self.ttl_seconds = ttl_seconds
        self._values: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: str):
        """命中后移动到队尾；过期条目立即删除并计为未命中。"""
        with self._lock:
            value = self._values.get(key)
            if value is None:
                self.misses += 1
                return None
            expires, payload = value
            if expires < time.monotonic():
                self._values.pop(key, None)
                self.misses += 1
                return None
            self._values.move_to_end(key)
            self.hits += 1
            return payload

    def put(self, key: str, value: object) -> None:
        """写入缓存并限制容量，防止长时间运行时内存无限增长。"""
        with self._lock:
            self._values[key] = (time.monotonic() + self.ttl_seconds, value)
            self._values.move_to_end(key)
            while len(self._values) > self.capacity:
                self._values.popitem(last=False)


class KnowledgeBase:
    """启动时同步加载本地真实资料；所有检索均保留案例来源。"""

    FIELD_MAP = {"现象": "symptom", "排查步骤": "inspection", "根本原因": "root_cause", "处理方案": "solution", "预防措施": "prevention"}
    SYNONYMS = {"马达": "电机", "发烫": "温度过高", "发热": "温度过高", "不转": "无法启动", "掉线": "通讯中断", "异响": "振动异响"}

    def __init__(self, knowledge_root: Path) -> None:
        self.knowledge_root = knowledge_root
        self.case_file = knowledge_root / "故障库" / "50个故障案例库.md"
        self.cases: list[FaultCase] = []
        self._by_id: dict[str, FaultCase] = {}
        self.document_frequency: Counter = Counter()
        self.average_length = 1.0
        self.cache = TTLCache()
        self.version = "kb-empty"
        self.load()

    @staticmethod
    def tokenize(text: str) -> list[str]:
        """中文按单字和二字词切分，英文故障码与数值作为完整 token 保留。"""
        lower = text.lower()
        latin = re.findall(r"[a-z]+\d+[a-z0-9-]*|\d+(?:\.\d+)?", lower)
        chinese = "".join(re.findall(r"[\u4e00-\u9fff]", lower))
        return latin + list(chinese) + [chinese[index:index + 2] for index in range(max(0, len(chinese) - 1))]

    @staticmethod
    def _vector(text: str, dimensions: int = 384) -> list[float]:
        """使用确定性字符 bigram 哈希向量，离线可复现且不冒充神经网络模型。"""
        compact = re.sub(r"\s+", "", text.lower())
        tokens = [compact[index:index + 2] for index in range(max(0, len(compact) - 1))]
        values = [0.0] * dimensions
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            position = int.from_bytes(digest[:4], "big") % dimensions
            values[position] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        return [value / norm for value in values]

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        """两个向量均已归一化，点积即为余弦相似度。"""
        return sum(a * b for a, b in zip(left, right))

    def load(self) -> None:
        """按案例标题切分，并跟踪一级分类；文件缺失时直接失败而不是加载演示数据。"""
        if not self.case_file.exists():
            raise FileNotFoundError(f"真实故障案例库不存在：{self.case_file}")
        text = self.case_file.read_text(encoding="utf-8-sig")
        category = "未分类"
        cases: list[FaultCase] = []
        matches = list(re.finditer(r"^###\s+案例\s*(\d+)｜([^\n]+)", text, re.M))
        headings = list(re.finditer(r"^#\s+第.+?：([^（\n]+)（案例", text, re.M))
        for index, match in enumerate(matches):
            start = match.start()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            previous = [heading for heading in headings if heading.start() < start]
            category = previous[-1].group(1).strip() if previous else category
            content = text[start:end].split("\n---\n")[0].strip()
            number = int(match.group(1))
            case = FaultCase(
                case_id=f"CASE-{number:02d}",
                title=f"案例 {number:02d}｜{match.group(2).strip()}",
                category=category,
                content=content,
                source=f"故障库/50个故障案例库.md#案例-{number:02d}",
            )
            for line in content.splitlines()[1:]:
                field_match = re.match(r"-\s*\*\*(.+?)\*\*[：:]\s*(.*)", line.strip())
                if field_match and field_match.group(1) in self.FIELD_MAP:
                    setattr(case, self.FIELD_MAP[field_match.group(1)], field_match.group(2).strip())
            case.terms = Counter(self.tokenize(case.content))
            case.vector = self._vector(case.content)
            cases.append(case)
        self.cases = cases
        self._by_id = {case.case_id: case for case in cases}
        self.document_frequency = Counter()
        for case in cases:
            self.document_frequency.update(case.terms.keys())
        lengths = [sum(case.terms.values()) for case in cases]
        self.average_length = sum(lengths) / max(1, len(lengths)) or 1.0
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        self.version = f"kb-{digest}"
        self.cache = TTLCache()

    def normalize(self, query: str) -> str:
        """展开少量明确工业同义词，同时保留原词，避免改写丢失故障现象。"""
        additions = [replacement for source, replacement in self.SYNONYMS.items() if source in query]
        return query + (" " + " ".join(additions) if additions else "")

    def _bm25(self, case: FaultCase, query_terms: list[str], k1: float = 1.5, b: float = 0.75) -> float:
        """计算单案例 BM25；词频饱和和长度归一化避免长文档天然占优。"""
        total = max(1, len(self.cases))
        length = max(1, sum(case.terms.values()))
        score = 0.0
        for term in query_terms:
            frequency = case.terms.get(term, 0)
            if not frequency:
                continue
            df = self.document_frequency[term]
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            score += idf * frequency * (k1 + 1) / (frequency + k1 * (1 - b + b * length / self.average_length))
        return score

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        """分别排名 BM25 与向量结果，再使用 RRF 融合并输出通道得分。"""
        normalized = self.normalize(query)
        cache_key = f"{self.version}:{normalized}:{top_k}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        query_terms = self.tokenize(normalized)
        query_vector = self._vector(normalized)
        bm25_raw = [(case, self._bm25(case, query_terms)) for case in self.cases]
        vector_raw = [(case, max(0.0, self._cosine(query_vector, case.vector))) for case in self.cases]
        bm25_ranked = sorted(bm25_raw, key=lambda item: item[1], reverse=True)
        vector_ranked = sorted(vector_raw, key=lambda item: item[1], reverse=True)
        bm25_scores = dict((case.case_id, score) for case, score in bm25_raw)
        vector_scores = dict((case.case_id, score) for case, score in vector_raw)
        ranks: dict[str, dict[str, int]] = {}
        for channel, ranked in (("bm25", bm25_ranked), ("vector", vector_ranked)):
            for rank, (case, score) in enumerate(ranked, start=1):
                if score > 0:
                    ranks.setdefault(case.case_id, {})[channel] = rank
        fused = []
        for case in self.cases:
            case_ranks = ranks.get(case.case_id, {})
            rrf = sum(1.0 / (60 + rank) for rank in case_ranks.values())
            # 标题和现象与用户词重叠时加权，故障码完全匹配额外保护。
            title_terms = set(self.tokenize(case.title + " " + case.symptom))
            overlap = len(set(query_terms) & title_terms) / max(1, len(set(query_terms)))
            codes = re.findall(r"[A-Za-z]+\d+[A-Za-z0-9-]*", query)
            exact = 0.2 if codes and all(code.lower() in case.content.lower() for code in codes) else 0.0
            score = min(0.99, rrf * 10 + overlap * 0.35 + exact)
            if score > 0.015:
                fused.append({
                    "case_id": case.case_id,
                    "title": case.title,
                    "category": case.category,
                    "score": round(score, 4),
                    "source": case.source,
                    "content": case.content,
                    "channel_scores": {"bm25": round(bm25_scores[case.case_id], 4), "vector": round(vector_scores[case.case_id], 4)},
                })
        result = sorted(fused, key=lambda item: item["score"], reverse=True)[:top_k]
        self.cache.put(cache_key, result)
        return result

    def list_cases(self, query: str = "", limit: int = 10) -> list[dict]:
        """空查询返回原始顺序，非空查询复用同一混合检索逻辑。"""
        if query:
            return [{key: value for key, value in hit.items() if key != "content"} for hit in self.search(query, limit)]
        return [case.summary() for case in self.cases[:limit]]

    def get(self, case_id: str) -> FaultCase | None:
        """通过稳定案例编号获取结构化原文，用于 Agent 六要素生成。"""
        return self._by_id.get(case_id)
