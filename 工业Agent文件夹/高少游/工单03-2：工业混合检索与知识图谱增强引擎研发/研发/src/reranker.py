# -*- coding: utf-8 -*-
"""重排器封装：超时降级可观测。"""
from src.rag.retrieval import HeuristicReranker


class SafeReranker(HeuristicReranker):
    def __init__(self, timeout_ms=200):
        super().__init__(timeout_ms=timeout_ms)
        self.calls = 0
        self.degraded_calls = 0

    def rerank(self, query, cands, k=3):
        self.calls += 1
        out = super().rerank(query, cands, k)
        if self.degraded:
            self.degraded_calls += 1
        return out

    def stats(self):
        return {"calls": self.calls, "degraded": self.degraded_calls,
                "last_latency_ms": round(self.last_latency_ms, 2), "timeout_ms": self.timeout_ms}
