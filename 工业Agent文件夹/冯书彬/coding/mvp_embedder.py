"""确定性 1024 维字符哈希向量化器（bge-large-zh-v1.5 离线代理）。

职责：将文本映射为 1024 维 L2 归一化向量，支持 Cosine 相似度计算。
重要：本实现是 DETERMINISTIC_PROXY，不是 bge 模型。设计目的是让 MVP 基线
      在无 GPU/无模型的环境下可复现、可审计，并真实暴露短码语义漂移缺陷。
      向量由"词项哈希 + 区分度加权"构成：短码/专业型号获得高权重，
      因此 ERR04 与 ERR02 因共享字符会彼此靠近——复现工单所述漂移现象。
"""
import hashlib
import math
import re
from typing import Dict, List

from mvp_config import MvpConfig

# 高频通用词（对区分文档无帮助，降权以模拟语义向量的注意力分布）
STOPWORDS = {"处理", "故障", "怎么", "什么", "设备", "需要", "怎么修", "怎么办",
             "案例", "检查", "问题", "出现", "如何", "原因", "怎么处", "怎么处理",
             "一下", "进行", "相关", "根据", "标准", "要求", "系统", "工作"}


class CharHashEmbedder:
    """基于词项/字符 n-gram 哈希的确定性嵌入器，向量维度固定 1024。"""

    def __init__(self, dim: int = MvpConfig.EMBED_DIM) -> None:
        """初始化嵌入器。"""
        self.dim = dim

    def embed(self, text: str) -> List[float]:
        """将文本编码为 L2 归一化稠密向量。

        Args:
            text: 输入文本（chunk 原文或 query）。
        Returns:
            长度为 dim 的浮点向量，模长为 1（零向量返回全 0）。
        """
        vec = [0.0] * self.dim
        for token, weight in self._tokens(text).items():
            idx = int.from_bytes(
                hashlib.md5(token.encode("utf-8")).digest()[:4], "big"
            ) % self.dim
            vec[idx] += weight
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:
            return vec
        return [v / norm for v in vec]

    @staticmethod
    def _tokens(text: str) -> Dict[str, float]:
        """提取词项并加权：代码/型号高权重，中文词中权重，停用词跳过。

        代码类 token（ERR04、KM1、6208）因字符短且相互重叠，会被哈希到
        相近语义空间，这正是通用向量无法区分工业短码的根因复现。
        """
        out: Dict[str, float] = {}
        # 1) 英文/数字混合代码与型号（最高权重）
        for code in re.findall(r"[A-Za-z][A-Za-z0-9./\-]{1,}|\d+(?:\.\d+)?[A-Za-z]?",
                               text):
            if len(code) >= 2:
                out["CODE:" + code.upper()] = out.get("CODE:" + code.upper(), 0) + 3.0
        # 2) 中文 2~4 字词（中权重，跳过停用词）
        chinese = re.sub(r"[^\u4e00-\u9fa5]", " ", text)
        for seg in chinese.split():
            for n in (2, 3, 4):
                for i in range(len(seg) - n + 1):
                    gram = seg[i:i + n]
                    if gram in STOPWORDS:
                        continue
                    out["ZH:" + gram] = out.get("ZH:" + gram, 0) + (2.0 / n)
        return out

    @staticmethod
    def cosine(a: List[float], b: List[float]) -> float:
        """计算两个已归一化向量的余弦相似度（纯 Python，无第三方依赖）。"""
        return sum(x * y for x, y in zip(a, b))
