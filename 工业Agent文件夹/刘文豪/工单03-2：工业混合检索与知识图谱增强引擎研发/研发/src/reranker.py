"""工单5（03-2）—— Reranker 精排（BGE Reranker 等价实现）。

生产态使用 BAAI/bge-reranker-large；开发态用词项重叠 + 工业代码精确匹配
的确定性打分替代，接口一致。支持故障注入（fail_mode）以验证超时/重试/
降级（fallback）链路。
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.models import Chunk   # noqa: E402
from farmind.text import tokenize  # noqa: E402

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")


class BgeReranker:
    """候选块精排器。"""

    def __init__(self, fail_mode: bool = False, latency_ms: float = 0.0) -> None:
        self.fail_mode = fail_mode       # True 时模拟服务超时，用于降级演练
        self.latency_ms = latency_ms     # 模拟推理耗时

    def score(self, query: str, chunk: Chunk) -> float:
        """单块打分：词项重叠 0.6 + 工业代码精确命中 0.4。"""
        q_tokens = set(tokenize(query))
        c_tokens = set(tokenize(chunk.content))
        overlap = len(q_tokens & c_tokens) / max(1, len(q_tokens))
        q_codes = {c.upper() for c in CODE_PATTERN.findall(query)}
        c_codes = {c.upper() for c in CODE_PATTERN.findall(chunk.content)}
        code_hit = 1.0 if (q_codes and q_codes & c_codes) else 0.0
        return round(0.6 * overlap + 0.4 * code_hit, 6)

    def rerank(self, query: str, candidates: List[Tuple[Chunk, float]], top_k: int = 3
               ) -> List[Tuple[Chunk, float]]:
        """对候选 (chunk, rrf_score) 精排，返回 Top-K (chunk, rerank_score)。"""
        if self.fail_mode:
            time.sleep(self.latency_ms / 1000 or 0.005)
            raise TimeoutError("Reranker 服务超时（模拟故障）")
        if self.latency_ms:
            time.sleep(self.latency_ms / 1000)
        scored = [(chunk, self.score(query, chunk)) for chunk, _ in candidates]
        # 精排分数为主，RRF 分数为辅，避免完全覆盖召回信息
        by_chunk = {c.chunk_id: s for c, s in candidates}
        scored.sort(key=lambda x: (x[1], by_chunk.get(x[0].chunk_id, 0)), reverse=True)
        return scored[:top_k]
