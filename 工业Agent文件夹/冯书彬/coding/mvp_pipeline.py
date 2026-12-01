"""MVP 问答主链：检索 → 简单 Prompt 拼接 → 生成 → 白盒观测。

职责：封装"提问与检索""生成与溯源""白盒观测"三个链路环节。
说明：生成端使用模板化 Prompt 拼接（无外部 LLM），如实标注 TEMPLATE_PROMPT_CONCAT；
      检索严格 Dense-only Top-3，不实现黑话增强/混合检索/图谱（工单范围红线）。
"""
import time
from typing import Dict, List

from mvp_config import MvpConfig
from mvp_vectordb import MemoryVectorDB

PROMPT_TEMPLATE = (
    "你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。\n"
    "背景知识：{context}\n用户问题：{query}\n请给出清晰的排查与维修步骤："
)


class MvpPipeline:
    """纯向量 RAG 最小闭环，支持逐环节观测。"""

    def __init__(self, db: MemoryVectorDB) -> None:
        """注入已建好的向量索引。"""
        self.db = db

    def answer(self, query: str) -> Dict:
        """执行完整问答链并返回白盒可观测结果。

        Args:
            query: 自然语言描述或故障短码（如 ERR04、KM1）。
        Returns:
            含 answer/retrieved/observability 的字典。
        """
        start = time.perf_counter()
        retrieved = self.db.search(query, MvpConfig.TOP_K)
        context = "\n---\n".join(c["text"] for c in retrieved)
        prompt = PROMPT_TEMPLATE.format(context=context, query=query)
        answer = self._generate(prompt, query, retrieved)
        latency = (time.perf_counter() - start) * 1000
        in_tokens = self._estimate_tokens(prompt)
        out_tokens = self._estimate_tokens(answer)
        return {
            "query": query,
            "answer": answer,
            "retrieved": retrieved,
            "observability": {
                "latency_ms": round(latency, 1),
                "prompt_chars": len(prompt),
                "token_in": in_tokens,
                "token_out": out_tokens,
                "embed_proxy": MvpConfig.EMBED_PROXY,
                "generator_proxy": MvpConfig.GENERATOR_PROXY,
            },
        }

    @staticmethod
    def _generate(prompt: str, query: str, chunks: List[Dict]) -> str:
        """基于召回片段生成排查建议（模板拼接，无外部模型调用）。"""
        parts = [f"根据知识库召回 {len(chunks)} 个相关片段，针对“{query}”：", ""]
        for i, c in enumerate(chunks, 1):
            clue = c["text"].split("\n")[0][:60]
            parts.append(f"{i}. 参考《{c['source_doc']}》{c['section']}：{clue}")
        parts.append("")
        parts.append("建议按上述文档中的排查步骤逐项检查，作业前确认已完成停电、验电、挂牌上锁。")
        parts.append("【来源】" + "；".join(
            f"{c['source_doc']}#{c['section']}" for c in chunks))
        return "\n".join(parts)

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """用字符数近似 Token 消耗（中文约 1.5 字符/token）。"""
        return int(len(text) / 1.5)
