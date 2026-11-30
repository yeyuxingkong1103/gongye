# -*- coding: utf-8 -*-
"""MVP 在线检索服务（单路稠密检索 Dense-only，Top-3 截取）

职责单一：加载离线建库产物，对外提供 dense_search(query) → Top-K Chunk 卡片
（含源文档/相似度分数/字符长度/正文），供白盒工作台与批量评测共用。
"""
import json
import os
import sys
import time
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import INDEX_DIR, TOP_K


class Retriever:
    """Dense-only 检索器：单机 numpy 余弦实现（MVP 基线口径）"""

    def __init__(self):
        meta = json.load(open(os.path.join(INDEX_DIR, "index.meta.json"), encoding="utf-8"))
        self.dim = meta["dim"]
        self.vectors = np.load(os.path.join(INDEX_DIR, "vectors.npy"))
        self.chunks = [json.loads(l) for l in
                       open(os.path.join(INDEX_DIR, "chunks.jsonl"), encoding="utf-8")]
        self.model_name = meta["model"]
        self.mode = meta["mode"]
        # 与建库端保持同一嵌入模型口径
        if self.mode == "st":
            from sentence_transformers import SentenceTransformer
            self._emb = SentenceTransformer(self.model_name)
        else:
            from mvp_ingest import Embedder
            self._emb = Embedder() # 兜底口径走 n-gram 哈希

    def search(self, query, top_k=TOP_K):
        """单路稠密检索：返回 [{chunk_id, doc, chars, score, text}]，附耗时(ms)

        注：bge 系列官方规范要求对短查询添加检索指令前缀（查询侧编码加指令，
        文档侧不加）——这是嵌入模型的正确用法，不属于后续优化阶段的高级检索技巧。
        """
        t0 = time.time()
        qv = self._emb.encode([query])
        # 余弦相似度（建库端已归一化，此处对查询向量再归一化一次保险）
        qv = qv / (np.linalg.norm(qv, axis=1, keepdims=True) or 1.0)
        sims = (self.vectors @ qv[0]) # 一次性矩阵乘完成全库打分
        idx = np.argsort(-sims)[:top_k] # 相似度降序取 Top-K
        results = [{
            "chunk_id": self.chunks[i]["chunk_id"],
            "doc": self.chunks[i]["doc"],
            "offset": self.chunks[i]["offset"],
            "chars": self.chunks[i]["chars"],
            "score": float(sims[i]),
            "text": self.chunks[i]["text"],
        } for i in idx]
        cost_ms = int((time.time() - t0) * 1000)
        return results, cost_ms


def load_retriever_cached():
    """进程级单例：Streamlit/评测脚本共用一份内存索引，避免重复加载"""
    global _RT
    try:
        return _RT
    except NameError:
        _RT = Retriever()
        return _RT


if __name__ == "__main__":
    # 冒烟自测：两类典型提问（自然语言 / 工业短码）
    rt = load_retriever_cached()
    for q in ["电机轴承温度过高怎么办", "ERR04"]:
        hits, ms = rt.search(q)
        print(f"\nQ: {q} (检索耗时 {ms}ms)")
        for h in hits:
            print(f" {h['score']:.4f} {h['doc']}#{h['offset']} {h['text'][:60]!r}")
