# -*- coding: utf-8 -*-
"""任务3：Reranker 精排（超时/重试/失败降级）。

优先加载本地 BGE Reranker（bge-reranker-base）做 Cross-Encoder 精排；
模型不可用或调用失败时，**必须**降级为规则重排并在响应中标记
reranker_status=fallback / rule_reranker，禁止因 Reranker 故障导致链路不可用。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.text import extract_codes, tokenize

try:
    from sentence_transformers import CrossEncoder
except Exception:  # pragma: no cover
    CrossEncoder = None


@dataclass
class RerankResult:
    items: List[Dict]
    status: str
    latency_ms: float
    retries: int = 0
    error: Optional[str] = None
    scores: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict:
        return {"items": [{k: v for k, v in it.items() if k != "payload"} | {
            "doc_id": it.get("payload", {}).get("doc_id"),
            "section": it.get("payload", {}).get("section"),
            "score": round(it.get("rerank_score", 0.0), 4),
        } for it in self.items],
            "status": self.status, "latency_ms": round(self.latency_ms, 2),
            "retries": self.retries, "error": self.error}


class BaseReranker:
    def score(self, query: str, candidates: List[Dict]) -> List[float]:
        raise NotImplementedError

    def rerank(self, query: str, candidates: List[Dict], top_k: int = CONFIG.FINAL_TOP_K) -> RerankResult:
        t0 = time.perf_counter()
        scores = self.score(query, candidates)
        for cand, s in zip(candidates, scores):
            cand["rerank_score"] = float(s)
        ranked = sorted(candidates, key=lambda x: x["rerank_score"], reverse=True)[:top_k]
        return RerankResult(items=ranked, status="ok",
                            latency_ms=(time.perf_counter() - t0) * 1000,
                            scores={c["chunk_id"]: round(float(s), 4) for c, s in zip(candidates, scores)})


class RuleReranker(BaseReranker):
    """离线规则精排：短码精确匹配 > 实体覆盖 > 词面重合 > 向量相似度。

    在没有本地 Cross-Encoder 权重时作为**强制可用**的精排器：
    - 以 IDF 加权词面覆盖率衡量"查询意图被片段回答的程度"，避免高频词刷分；
    - 叠加故障短码/元器件编码命中、章节标题命中、RRF 与向量分；
    - 增加文档标题先验与问题类型路由（点检判据/备件选型/应急处置/安全制度），
      解决"同一案例库内不同案例难以区分"和"判据类问题被故障案例挤占"两类问题。
    """

    # 问题类型 → (标题关键词, 先验加分)，标题命中即认为是该问题应查的文档类型
    INTENT_PRIORS = (
        (re.compile(r"判据|合格|标准|几次|周期|多少"), ("点检", "保养", "标准"), 0.35),
        (re.compile(r"备件|型号|选型|库存|缺货"), ("备件",), 0.45),
        (re.compile(r"应急|强送|处理|怎么办|抢修"), ("应急",), 0.30),
        (re.compile(r"违章|红线|要求"), ("制度", "红线"), 0.30),
    )

    def __init__(self, idf: Optional[Dict[str, float]] = None) -> None:
        self.idf: Dict[str, float] = dict(idf or {})

    def score(self, query: str, candidates: List[Dict]) -> List[float]:
        q_tokens = {t for t in tokenize(query) if len(t) > 1}
        q_codes = {c.upper() for c in extract_codes(query.upper())}
        weight_total = sum(self.idf.get(t, 1.0) for t in q_tokens) or 1.0
        rrf_max = max([float(c.get("rrf_score") or 0.0) for c in candidates] or [1.0]) or 1.0
        out: List[float] = []
        for cand in candidates:
            p = cand.get("payload", cand)
            doc_path = p.get("doc_path") or ""
            doc_title = doc_path.split("/")[-1].rsplit(".", 1)[0]
            text = f"{p.get('section', '')} {p.get('text', '')}"
            upper = text.upper()
            tokens = set(tokenize(text))
            # IDF 加权词面覆盖：查询中稀缺词被命中时得分更高
            coverage = sum(self.idf.get(t, 1.0) for t in q_tokens if t in tokens) / weight_total
            section = p.get("section") or ""
            section_tokens = set(tokenize(section))
            section_cov = len(q_tokens & section_tokens) / max(1, len(q_tokens))
            code_hit = sum(1 for c in q_codes if c in upper)
            title_prior = len(q_tokens & set(tokenize(doc_title))) / max(1, len(q_tokens))
            intent_prior = 0.0
            for pattern, keywords, bonus in self.INTENT_PRIORS:
                if pattern.search(query) and any(k in doc_title for k in keywords):
                    intent_prior = max(intent_prior, bonus)  # 取最高先验，避免叠加虚高
            dense = float(cand.get("dense_score") or 0.0)
            rrf_norm = float(cand.get("rrf_score") or 0.0) / rrf_max
            score = (1.0 * coverage + 0.6 * section_cov + 0.8 * code_hit +
                     0.4 * rrf_norm + 0.15 * dense + 0.25 * title_prior + intent_prior)
            if q_codes and code_hit == 0:
                score *= 0.7   # 含明确短码的查询，未命中短码的片段降权
            out.append(score)
        return out


class BGEReranker(BaseReranker):
    def __init__(self, model_path: str = CONFIG.RERANK_MODEL) -> None:
        self.model_path = model_path
        self._model = None

    def _ensure(self):
        if not Path(self.model_path).exists():
            raise FileNotFoundError(f"本地 Reranker 模型不存在：{self.model_path}")
        if CrossEncoder is None:
            raise RuntimeError("sentence-transformers CrossEncoder 不可用")
        if self._model is None:
            self._model = CrossEncoder(self.model_path, device="cpu", max_length=512)
        return self._model

    def score(self, query: str, candidates: List[Dict]) -> List[float]:
        model = self._ensure()
        pairs = [[query, f"{c.get('payload', c).get('section', '')} {c.get('payload', c).get('text', '')}"]
                 for c in candidates]
        return [float(s) for s in model.predict(pairs)]


class RerankerService:
    """带超时/重试/降级的重排服务。"""

    def __init__(self, reranker: Optional[BaseReranker] = None) -> None:
        self.reranker = reranker or self._build()

    @staticmethod
    def _build() -> BaseReranker:
        if Path(CONFIG.RERANK_MODEL).exists():
            try:
                return BGEReranker()
            except Exception:
                return RuleReranker()
        return RuleReranker()

    def rerank(self, query: str, candidates: List[Dict], top_k: int = CONFIG.FINAL_TOP_K,
               force_fail: bool = False) -> RerankResult:
        attempts = 0
        last_error = None
        if force_fail:
            return self._fallback(query, candidates, top_k, "forced_failure", 0)
        for attempt in range(CONFIG.RERANK_RETRY + 1):
            attempts = attempt
            try:
                t0 = time.perf_counter()
                result = self.reranker.rerank(query, candidates, top_k)
                elapsed = (time.perf_counter() - t0) * 1000
                if elapsed > CONFIG.RERANK_TIMEOUT_S * 1000:
                    raise TimeoutError(f"Reranker 耗时 {elapsed:.0f}ms 超过 {CONFIG.RERANK_TIMEOUT_S}s")
                status = "ok" if isinstance(self.reranker, BGEReranker) else "rule_reranker"
                result.status = status
                result.retries = attempt
                return result
            except Exception as exc:
                last_error = str(exc)
                time.sleep(0.05 * (2 ** attempt))
        return self._fallback(query, candidates, top_k, last_error or "unknown", attempts)

    @staticmethod
    def _fallback(query: str, candidates: List[Dict], top_k: int, error: str, retries: int) -> RerankResult:
        """降级：直接用 RRF 顺序，标记 fallback，链路不中断。"""
        ranked = sorted(candidates, key=lambda x: x.get("rrf_score", 0.0), reverse=True)[:top_k]
        return RerankResult(items=ranked, status="fallback", latency_ms=0.0,
                            retries=retries, error=error)
