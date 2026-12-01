# -*- coding: utf-8 -*-
"""
文本向量化（Embedding）模块
==========================
工单02 指定：通用开源中文嵌入模型 BAAI/bge-large-zh-v1.5，维度 1024。

现实约束：本实验机无法访问 HuggingFace（模型约 1.3GB 无法下载），因此提供三种后端：
    1) bge         —— 生产路径，sentence-transformers 加载 bge-large-zh-v1.5，输出 1024 维；
    2) tfidf_svd   —— 离线语义兜底：字符 n-gram TF-IDF + SVD 降到 1024 维（需 fit 语料）；
    3) hashing     —— 离线哈希投影：字符 n-gram 直接哈希到 1024 维（无需 fit，最快）。

三者对外接口完全一致（dim=1024、L2 归一化、余弦相似度），切换只改环境变量，
便于在答辩现场说明"同一套链路，换模型不改代码"。
"""
import hashlib
import os
from typing import List

import numpy as np

from .config import SETTINGS


class BaseEmbedder:
    """嵌入器抽象基类：定义统一契约。"""

    name = "base"
    dim = SETTINGS.embedding_dim

    def fit(self, texts: List[str]) -> "BaseEmbedder":
        """离线语料拟合（BGE 与 hashing 无需拟合，直接返回自身）。"""
        return self

    def encode(self, texts: List[str]) -> np.ndarray:
        """把文本编码为 (n, dim) 的 float32 矩阵，且每行 L2 归一化。"""
        raise NotImplementedError

    @staticmethod
    def _l2_normalize(mat: np.ndarray) -> np.ndarray:
        """按行做 L2 归一化：余弦相似度此时等价于向量内积。"""
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (mat / norms).astype("float32")


class HashingEmbedder(BaseEmbedder):
    """字符 n-gram 哈希投影（离线兜底 #1）。

    原理：把"连续 1~3 个字符"作为特征，用哈希函数映射到 1024 个桶并累加计数，
    再做 L2 归一化。它对中文短语有基本区分度，但**不具备真正的语义泛化能力**，
    正好用来复现"通用向量检索在工业短码上失效"的缺陷。
    """

    name = "hashing-char-ngram-1024"

    def __init__(self, dim: int = None, ngram_range=(1, 3)):
        self.dim = dim or SETTINGS.embedding_dim
        self.ngram_range = ngram_range

    def _grams(self, text: str) -> List[str]:
        """生成字符 n-gram（去空白，保留标点，贴近中文检索习惯）。"""
        s = "".join(text.split())
        grams = []
        for n in range(self.ngram_range[0], self.ngram_range[1] + 1):
            grams.extend(s[i:i + n] for i in range(max(0, len(s) - n + 1)))
        return grams

    def encode(self, texts: List[str]) -> np.ndarray:
        mat = np.zeros((len(texts), self.dim), dtype="float32")
        for row, text in enumerate(texts):
            for g in self._grams(text):
                # md5 保证跨进程稳定（Python 内置 hash 带随机盐，不能用）
                idx = int(hashlib.md5(g.encode("utf-8")).hexdigest()[:8], 16) % self.dim
                mat[row, idx] += 1.0
            # 次线性缩放，抑制长文本的计数优势
            mat[row] = np.log1p(mat[row])
        return self._l2_normalize(mat)


class LsaEmbedder(BaseEmbedder):
    """LSA 潜在语义嵌入（离线兜底 #2，纯 numpy 实现，不依赖 sklearn）。

    步骤：
        1. 分词：jieba 词 + 字符二元组（覆盖专业短语与错别字）；
        2. 统计 TF-IDF（次线性 TF + 平滑 IDF），词表按文档频率截断；
        3. 对"文档 × 词"矩阵做 SVD，取前 k 个奇异向量作为语义空间；
        4. 文档/查询都投影到该空间，L2 归一化后即可用余弦比较；维度补齐到 1024。
    效果：比字符哈希更懂"同义改写"，但对 ERR04/ERR02 这类库外短码依旧无能为力——
    这正是工单02 要暴露的"通用向量语义漂移"缺陷。
    """

    name = "lsa-jieba-1024"

    def __init__(self, dim: int = None, max_vocab: int = 20000):
        self.dim = dim or SETTINGS.embedding_dim
        self.max_vocab = max_vocab
        self.vocab = {}          # token -> 列号
        self.idf = None          # np.ndarray
        self.proj = None         # 词空间 -> 语义空间 的投影矩阵 (vocab, k)
        self._jieba = None

    # ------------------------------------------------------------------ 分词
    def _cut(self, text: str) -> List[str]:
        """切词：jieba 词（权重靠重复两次强化）+ 字符 bigram/trigram。"""
        if self._jieba is None:
            try:
                import jieba
                jieba.setLogLevel(20)
                self._jieba = jieba
            except Exception:
                self._jieba = False
        s = "".join(text.split())
        tokens = []
        if self._jieba:
            words = [w for w in self._jieba.cut(s) if len(w.strip()) > 1]
            tokens.extend(words)
            tokens.extend(words)          # 词级特征重复一次，避免被字符特征淹没
        else:
            tokens.extend(list(s))
        tokens.extend(s[i:i + 2] for i in range(max(0, len(s) - 1)))
        tokens.extend(s[i:i + 3] for i in range(max(0, len(s) - 2)))
        return tokens

    # ------------------------------------------------------------------ 拟合
    def fit(self, texts: List[str]) -> "LsaEmbedder":
        """在语料上建立词表、IDF 与 SVD 投影矩阵。"""
        tokenized = [self._cut(t) for t in texts]
        # 文档频率 → 词表（保留信息量最大的 max_vocab 个词）
        df = {}
        for toks in tokenized:
            for w in set(toks):
                df[w] = df.get(w, 0) + 1
        keep = sorted(df.items(), key=lambda kv: (-kv[1], kv[0]))[:self.max_vocab]
        self.vocab = {w: i for i, (w, _) in enumerate(keep)}

        n_doc = len(texts)
        self.idf = np.array([np.log((1 + n_doc) / (1 + df[w])) + 1.0 for w, _ in keep], dtype="float32")

        mat = np.zeros((n_doc, len(self.vocab)), dtype="float32")
        for row, toks in enumerate(tokenized):
            counts = {}
            for w in toks:
                if w in self.vocab:
                    counts[w] = counts.get(w, 0) + 1
            for w, c in counts.items():
                mat[row, self.vocab[w]] = (1.0 + np.log(c)) * self.idf[self.vocab[w]]

        # 纯 numpy SVD：mat = U · S · Vt，取前 k 个右奇异向量作为投影
        k = min(self.dim, min(mat.shape) - 1)
        u, s, vt = np.linalg.svd(mat, full_matrices=False)
        self.proj = vt[:k].T.astype("float32")       # (vocab, k)
        self._k = k
        return self

    # ------------------------------------------------------------------ 编码
    def encode(self, texts: List[str]) -> np.ndarray:
        if self.proj is None:
            raise RuntimeError("LsaEmbedder 需要先 fit 语料")
        out = np.zeros((len(texts), self.dim), dtype="float32")
        for row, text in enumerate(texts):
            counts = {}
            for w in self._cut(text):
                if w in self.vocab:
                    counts[w] = counts.get(w, 0) + 1
            if not counts:
                continue
            vec = np.zeros(len(self.vocab), dtype="float32")
            for w, c in counts.items():
                vec[self.vocab[w]] = (1.0 + np.log(c)) * self.idf[self.vocab[w]]
            out[row, :self._k] = vec @ self.proj
        return self._l2_normalize(out)


class BgeEmbedder(BaseEmbedder):
    """BAAI/bge-large-zh-v1.5 生产嵌入器（有模型文件时启用）。"""

    name = "bge-large-zh-v1.5"

    def __init__(self, model_name: str = None, dim: int = None):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name or SETTINGS.embedding_model
        self.dim = dim or SETTINGS.embedding_dim
        # 本地优先，避免离线环境反复联网探测
        self.model = SentenceTransformer(self.model_name, local_files_only=True)

    def encode(self, texts: List[str]) -> np.ndarray:
        # bge 官方建议检索场景给 query 加指令前缀，这里保持基线"无增强"故不加
        vecs = self.model.encode(texts, batch_size=32, show_progress_bar=False,
                                 normalize_embeddings=True)
        return np.asarray(vecs, dtype="float32")


def build_embedder(texts: List[str], backend: str = None) -> BaseEmbedder:
    """按后端名构建嵌入器；bge 不可用时自动降级并打印原因（不静默失败）。"""
    backend = (backend or SETTINGS.embed_backend).lower()
    if backend == "bge":
        try:
            emb = BgeEmbedder()
            print("[embedder] 使用生产模型 %s（1024 维）" % emb.model_name)
            return emb
        except Exception as exc:  # 模型缺失/离线：降级到 LSA 保证链路可跑
            print("[embedder] BGE 不可用（%s），降级为 LSA" % exc)
            backend = "lsa"
    if backend in ("lsa", "tfidf_svd"):
        print("[embedder] 使用离线语义兜底：jieba + TF-IDF + SVD → 1024 维")
        return LsaEmbedder().fit(texts)
    print("[embedder] 使用离线哈希兜底：字符 n-gram → 1024 维")
    return HashingEmbedder()
