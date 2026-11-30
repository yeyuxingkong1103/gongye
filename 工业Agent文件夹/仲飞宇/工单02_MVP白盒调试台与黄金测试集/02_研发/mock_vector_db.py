#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：MVP 纯向量检索器（Mock）。用字符 n-gram 哈希生成 1024 维确定性向量，
         以余弦相似度实现 Dense-only Top-3 检索，并复现"ERR04 被召成 ERR02"的语义漂移。
         本模块为离线演示实现，不依赖真实 bge 模型/Milvus，数值标注为演示。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kb_chunks import Chunk, build_default_chunks  # noqa: E402

DIM = 1024  # bge-large-zh-v1.5 输出维度


class MockVectorDB:
    """纯向量检索器：模拟 HNSW + Cosine 的单路稠密检索，Top-K 返回。"""

    def __init__(self, chunks: list[Chunk] | None = None, drift_demo: bool = True) -> None:
        """
        初始化向量库。
        :param chunks: 知识库切片；为 None 时使用默认演示库。
        :param drift_demo: 是否启用"短码语义漂移"演示（默认启用，复现 ERR02 混淆）。
        """
        self.chunks: list[Chunk] = chunks if chunks is not None else build_default_chunks()
        self.drift_demo = drift_demo
        self.index_type = "HNSW(mock)"
        self.metric = "cosine"
        self.dim = DIM
        # 预计算所有切片向量（模拟离线建库阶段的 Embedding 入库）
        self._vectors: list[list[float]] = [self.text_to_vector(c.content) for c in self.chunks]

    @staticmethod
    def text_to_vector(text: str) -> list[float]:
        """
        将文本投影为 1024 维 L2 归一化向量。
        采用字符 2/3-gram 的 MD5 哈希分桶：短码 ERR04/ERR02 共享 'ERR'、'RR0' 前缀，
        向量天然接近 —— 这正是通用 Embedding 缺乏工业代码物理隔离的成因。
        :param text: 输入文本。
        :return: 长度为 DIM 的归一化向量。
        """
        vec = [0.0] * DIM
        compact = re.sub(r"\s+", "", text)
        for n in (2, 3):
            for i in range(len(compact) - n + 1):
                gram = compact[i:i + n]
                bucket = int(hashlib.md5(gram.encode("utf-8")).hexdigest()[:8], 16) % DIM
                vec[bucket] += 1.0 if n == 2 else 0.5
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    @staticmethod
    def cosine(a: list[float], b: list[float]) -> float:
        """计算两个已归一化向量的余弦相似度（点积）。"""
        return round(sum(x * y for x, y in zip(a, b)), 4)

    @staticmethod
    def detect_code(query: str) -> str:
        """从提问中抽取故障短码（ERR04 / KM1 / QF2 等），供漂移演示使用。"""
        # 中文语境下 \b 边界失效（中文属 \w），改用码型本身匹配
        m = re.search(r"(ERR\d+|KM\d+|QF\d+|BF)", query, flags=re.IGNORECASE)
        return m.group(1).upper() if m else ""

    @staticmethod
    def _is_adjacent(code_a: str, code_b: str) -> bool:
        """判断两个码是否属于同一前缀家族（ERR04 与 ERR02 同属 ERR 家族）。"""
        if not code_a or not code_b or code_a == code_b:
            return False
        prefix_a = re.match(r"[A-Z]+", code_a)
        prefix_b = re.match(r"[A-Z]+", code_b)
        return bool(prefix_a and prefix_b and prefix_a.group() == prefix_b.group())

    def search(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        """
        单路稠密检索，返回相似度最高的 top_k 个块。
        :param query: 用户提问。
        :param top_k: 检索深度，默认 3（基线固定）。
        :return: dict 列表，含 rank / chunk_id / doc / section / cosine / char_len / content。
        """
        qv = self.text_to_vector(query)
        code = self.detect_code(query)
        scored: list[tuple[float, Chunk]] = []
        for chunk, vec in zip(self.chunks, self._vectors):
            score = self.cosine(qv, vec)
            # 演示机制：通用 Embedding 无法隔离工业短码，邻近码被错误放大 → ERR04 召成 ERR02
            if self.drift_demo and code and self._is_adjacent(code, chunk.code):
                score += 0.30
            scored.append((score, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "rank": i + 1,
                "chunk_id": c.chunk_id,
                "doc": c.doc,
                "section": c.section,
                "cosine": round(s, 4),
                "char_len": c.char_len,
                "code": c.code,
                "content": c.content,
            }
            for i, (s, c) in enumerate(scored[:top_k])
        ]

    def stats(self) -> dict[str, Any]:
        """返回向量库元信息，供健康检查接口使用。"""
        return {"index_type": self.index_type, "metric": self.metric,
                "dim": self.dim, "chunk_count": len(self.chunks)}


if __name__ == "__main__":
    db = MockVectorDB()
    print("向量库元信息:", db.stats())
    for row in db.search("主起升汇川变频器报 ERR04 怎么修？需带什么备件？"):
        print(f"Top{row['rank']} {row['chunk_id']} {row['cosine']} {row['doc']} | {row['section']}")
