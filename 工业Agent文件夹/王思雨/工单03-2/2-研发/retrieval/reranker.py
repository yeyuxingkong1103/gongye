"""Reranker 重排（工单03-2 任务3）。

BGE Reranker 对融合候选重排取 Top-3；超时 3s → 重试≤2（指数退避）→ 失败降级 RRF（标记 reranker_status=fallback）。
"""
from __future__ import annotations

import asyncio
import os

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger
from industrial_diag.utils.retry import call_with_resilience

logger = get_logger(__name__)


def _local_reranker_path() -> str | None:
    p = settings.project_root / "data/models/bge-reranker-large"
    return str(p) if p.exists() else None


class Reranker:
    def __init__(self, model: str = "BAAI/bge-reranker-large", timeout: float = 3.0,
                 max_retries: int = 2, fallback_to_rrf: bool = True,
                 max_text_len: int = 512) -> None:
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.fallback_to_rrf = fallback_to_rrf
        # 送入 reranker 的候选文本截断长度：提速 CPU 推理（bge-reranker-large ~0.5s/对 @CPU）
        self.max_text_len = max_text_len
        self._ce = None
        self._available: bool | None = None
        # 离线模式（FORCE_TFIDF / OFFLINE）且无本地权重：不下载重排模型，直接走 RRF 降级
        self._offline = (os.environ.get("FORCE_TFIDF", "").lower() in ("1", "true") or
                         os.environ.get("OFFLINE", "").lower() in ("1", "true")) and \
                        _local_reranker_path() is None

    def _load(self) -> None:
        if self._ce is not None:
            return
        if self._available is False:
            # 之前已确认加载失败（权重缺失/下载未完成），不再重复尝试，避免每查询阻塞
            raise RuntimeError("reranker unavailable (cached failure)")
        if self._offline:
            raise RuntimeError("offline mode: reranker model download disabled")
        from sentence_transformers import CrossEncoder  # 延迟导入
        local = _local_reranker_path()
        try:
            self._ce = CrossEncoder(local or self.model)
            self._available = True
        except Exception as e:  # 权重缺失/损坏/下载未完成 → 标记不可用，后续直接降级
            self._available = False
            logger.warning("Reranker 权重加载失败，标记不可用并降级 RRF: %s (local=%s)", e, local)
            raise

    def _compute(self, query: str, texts: list[str]) -> list[float]:
        self._load()
        pairs = [[query, t] for t in texts]
        return [float(x) for x in self._ce.predict(pairs)]  # type: ignore[union-attr]

    def preload(self) -> bool:
        """预热加载模型权重（首次 ~15s，之后命中内存）。

        必须在单次查询超时之外完成加载，否则 3s 超时会杀死首次加载，
        导致每查询都降级 RRF、hybrid 永远用不上 reranker。
        """
        if self._ce is not None:
            return True
        if self._available is False or self._offline:
            return False
        try:
            self._load()
            # 首条真实 predict 会触发 torch 线程/JIT 冷启动（CPU 上单条可多耗 5-10s），
            # 在此用一对哑文本预热，避免单次查询超时杀死首个真实请求。
            self._ce.predict([["__warmup__", "__warmup__"]])  # type: ignore[union-attr]
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning("Reranker 预热加载失败，降级 RRF: %s", e)
            return False

    async def rerank(self, query: str, candidates: list[dict], top_k: int = 3
                     ) -> tuple[list[dict], str]:
        """candidates: list of {"chunk": {...}, "score": ...}。返回 (top_k, status)。"""
        if not candidates:
            return [], "empty"
        # 预热加载（不计入单次查询 3s 超时）；失败直接降级 RRF
        if self._ce is None:
            if not self.preload():
                return candidates[:top_k], "fallback_rrf"
        texts = [(c["chunk"].get("text", "") or "")[: self.max_text_len] for c in candidates]

        async def factory():
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(None, self._compute, query, texts)

        res = await call_with_resilience(
            factory, timeout=self.timeout, max_retries=self.max_retries,
            backoff_base=0.3, name="reranker", fallback_marker="reranker_unavailable",
            fallback=lambda e: None,
        )
        if res.status == "ok" and res.value is not None:
            scores = res.value
            order = sorted(range(len(candidates)), key=lambda i: scores[i], reverse=True)[:top_k]
            out = []
            for i in order:
                c = dict(candidates[i])
                c["rerank_score"] = float(scores[i])
                out.append(c)
            return out, "ok"
        # 降级：保持 RRF 既有顺序
        logger.warning("Reranker 不可用/超时，降级 RRF 顺序: %s", res.error)
        return candidates[:top_k], "fallback_rrf"
