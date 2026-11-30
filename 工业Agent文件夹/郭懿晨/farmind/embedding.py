"""文本向量化。

默认后端 `hash`：基于字符 n-gram 的确定性哈希投影，无需下载模型即可
离线运行、单元测试稳定复现。切到 `bge` 时使用 BAAI/bge-large-zh-v1.5。
两种后端对外接口一致，业务代码无需感知差异。
"""

from __future__ import annotations

import hashlib
import re
from typing import Iterable, List

import numpy as np

from .config import Settings, get_settings

# 匹配工业短代码：ERR04 / KM1 / QF2 / SP-INV-IGBT-03 等
CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")


class HashEmbedding:
    """确定性哈希向量器（默认）。

    做法：对文本抽取 2/3 元字符 n-gram，用 MD5 稳定映射到 [0, dim)，
    累加计数后做 L2 归一化。工业代码（大写字母数字串）额外加权，
    保证短代码在向量空间中保有较高可辨识度。
    """

    def __init__(self, dim: int = 1024, code_boost: float = 2.0) -> None:
        self.dim = dim
        self.code_boost = code_boost

    @staticmethod
    def _stable_index(term: str, dim: int) -> int:
        """把任意字符串稳定映射到 [0, dim) 的桶下标。"""
        digest = hashlib.md5(term.encode("utf-8")).hexdigest()
        return int(digest[:8], 16) % dim

    def _tokens(self, text: str) -> Iterable[str]:
        """产出 n-gram 词项，并对工业代码加权。"""
        text = re.sub(r"\s+", " ", text.strip())
        if not text:
            return
        for n in (2, 3):
            for i in range(len(text) - n + 1):
                gram = text[i:i + n]
                yield gram
        # 工业短代码整体作为一个强词项
        for code in CODE_PATTERN.findall(text):
            for _ in range(int(self.code_boost)):
                yield f"__code__{code}"

    def encode(self, text: str) -> np.ndarray:
        """单条文本向量化。"""
        vec = np.zeros(self.dim, dtype=np.float32)
        for term in self._tokens(text):
            vec[self._stable_index(term, self.dim)] += 1.0
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec /= norm
        return vec

    def encode_batch(self, texts: List[str]) -> np.ndarray:
        """批量向量化，返回 (N, dim) 矩阵。"""
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self.encode(t) for t in texts])


class BgeEmbedding:
    """真实中文 Embedding（bge-large-zh-v1.5），生产态使用。"""

    def __init__(self, model_name: str = "BAAI/bge-large-zh-v1.5") -> None:
        from sentence_transformers import SentenceTransformer  # 延迟导入，避免离线报错
        self.model = SentenceTransformer(model_name)
        self.dim = self.model.get_sentence_embedding_dimension()

    def encode(self, text: str) -> np.ndarray:
        return self.model.encode(text, normalize_embeddings=True)

    def encode_batch(self, texts: List[str]) -> np.ndarray:
        return self.model.encode(texts, normalize_embeddings=True)


class EmbeddingModel:
    """向量化门面：根据配置选择后端，并统计调用成本。

    提供与前端/评测一致的 encode 接口，同时记录「Embedding Token 数」
    与「耗时」，满足工单03-2 的成本统计要求（近似 token = 字符数）。
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if self.settings.embedding_backend == "bge":
            self._impl = BgeEmbedding()
            self.dim = self._impl.dim
        else:
            self._impl = HashEmbedding(dim=self.settings.embedding_dim)
            self.dim = self.settings.embedding_dim
        self.total_tokens = 0      # 累计近似 token（字符数）
        self.call_count = 0

    def encode(self, text: str) -> np.ndarray:
        self.total_tokens += len(text)
        self.call_count += 1
        return self._impl.encode(text)

    def encode_batch(self, texts: List[str]) -> np.ndarray:
        self.total_tokens += sum(len(t) for t in texts)
        self.call_count += len(texts)
        return self._impl.encode_batch(texts)

    @staticmethod
    def cosine(a: np.ndarray, b: np.ndarray) -> float:
        """余弦相似度（输入已归一化时等价于点积）。"""
        denom = (np.linalg.norm(a) * np.linalg.norm(b)) or 1e-9
        return float(np.dot(a, b) / denom)

    def cost_report(self) -> dict:
        """输出 Embedding 成本估算（按每百万 token 0.1 元示例单价）。"""
        return {
            "call_count": self.call_count,
            "total_tokens": self.total_tokens,
            "cost_yuan": round(self.total_tokens / 1_000_000 * 0.1, 6),
            "backend": self.settings.embedding_backend,
            "dim": self.dim,
        }
