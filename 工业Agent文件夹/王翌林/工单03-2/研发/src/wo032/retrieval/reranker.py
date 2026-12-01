# -*- coding: utf-8 -*-
"""Reranker 精排：BGE Reranker（cross-encoder）+ 超时/重试/降级。

验收要求：
* 超时 3s、最多重试 2 次；
* 重试仍失败时降级为 RRF 融合顺序，响应标记 ``reranker_status="fallback"``，
  检索链路不得中断；
* 故障码精确匹配保护：命中 Query 故障码的切片在 Top-3 中保底；
* 全过程（尝试次数、耗时、错误）写入调用方 trace。
"""
from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Dict, List, Optional

from ..common.config import CONFIG


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + 2.718281828459045 ** (-x))


class LexicalReranker:
    """无模型环境的可解释精排：术语/实体重合度打分（不作为效果验收口径）。"""

    name = "lexical-overlap"

    def score(self, query: str, text: str) -> float:
        q_chars = {c for c in re.sub(r"\s", "", query) if "\u4e00" <= c <= "\u9fff"}
        t_chars = {c for c in re.sub(r"\s", "", text) if "\u4e00" <= c <= "\u9fff"}
        overlap = len(q_chars & t_chars) / max(1, len(q_chars))
        q_codes = set(re.findall(r"[A-Za-z]{2,}[0-9][A-Za-z0-9\-]*", query.upper()))
        code_hit = sum(1 for c in q_codes if c in text.upper())
        return round(0.7 * overlap + 0.3 * min(1.0, code_hit), 6)


class BGEReranker:
    """bge-reranker-v2-m3 cross-encoder（transformers 直连，CPU 可运行）。"""

    name = "bge-reranker-v2-m3"

    def __init__(self, model_path: str = CONFIG.RERANKER_MODEL) -> None:
        self.model_path = model_path
        self._tokenizer = None
        self._model = None
        self._torch = None
        self._lock = threading.Lock()

    def _ensure(self):
        if self._model is not None:
            return self._model
        import os

        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        torch.set_num_threads(CONFIG.TORCH_THREADS)
        self._torch = torch
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_path)
        self._model = AutoModelForSequenceClassification.from_pretrained(self.model_path)
        self._model.eval()
        return self._model

    def score_batch(self, query: str, texts: List[str],
                    max_length: int | None = None) -> List[float]:
        with self._lock:
            model = self._ensure()
            torch = self._torch
            scores: List[float] = []
            batch_size = CONFIG.RERANK_BATCH
            limit = int(max_length or CONFIG.RERANK_MAX_LENGTH)
            for start in range(0, len(texts), batch_size):
                batch = texts[start:start + batch_size]
                encoded = self._tokenizer([query] * len(batch), batch, padding=True,
                                          truncation=True, max_length=limit,
                                          return_tensors="pt")
                with torch.inference_mode():
                    logits = model(**encoded).logits.view(-1).float().tolist()
                scores.extend(logits)
        return scores


def build_engine(backend: str = CONFIG.RERANK_BACKEND):
    """按配置构建精排引擎；auto 优先真实 BGE，失败降级为词面精排。"""
    import os

    backend = os.getenv("WO32_RERANK_FORCE", backend)  # 测试可强制 lexical/off
    if backend == "off":
        return None
    if backend == "lexical":
        return LexicalReranker()
    try:
        engine = BGEReranker()
        engine.score_batch("预热", ["预热文本"])
        return engine
    except Exception:
        return LexicalReranker()


class RerankService:
    """带超时/重试/降级与短码保护的精排服务。"""

    def __init__(self, backend: str = "auto", timeout_s: float | None = None,
                 retry: int | None = None, top_n: int = 3,
                 entity_protection: bool = True,
                 max_candidates: int = 8, max_length: int = 128,
                 coverage_fn=None, coverage_weight: float = 3.0) -> None:
        self.timeout_s = float(timeout_s or CONFIG.RERANK_TIMEOUT_S)
        self.retry = int(CONFIG.RERANK_RETRY if retry is None else retry)
        self.top_n = top_n
        self.max_candidates = max_candidates
        self.max_length = max_length
        self.entity_protection = entity_protection
        self.backend = backend
        self.coverage_fn = coverage_fn
        self.coverage_weight = coverage_weight
        self.engine = build_engine(backend)
        self._pool = ThreadPoolExecutor(max_workers=1)

    def _clean_text(self, hit: Dict) -> str:
        """去掉切片头部“来源/部件/排查步骤”等模板行，让精排聚焦正文证据。"""
        text = hit.get("text") or ""
        text = re.sub(r"^(来源|部件|故障代码|排查步骤与安全要求|设备型号)：.*$", "",
                      text, flags=re.M)
        text = text.replace("【", " ").replace("】", " ")
        return re.sub(r"\n{2,}", "\n", text).strip()[:600]

    def _scores(self, query: str, hits: List[Dict]) -> List[float]:
        texts = [self._clean_text(h) for h in hits]
        engine = self.engine
        if engine is None:
            raise RuntimeError("reranker disabled")
        if isinstance(engine, LexicalReranker):
            return [engine.score(query, t) for t in texts]
        return engine.score_batch(query, texts, max_length=self.max_length)

    def rerank(self, query: str, hits: List[Dict],
               protected_codes: Optional[List[str]] = None,
               coverage_fn=None) -> Dict:
        start = time.perf_counter()
        if not hits:
            return {"hits": [], "status": "ok", "attempts": 0, "elapsed_ms": 0.0}
        hits = hits[:self.max_candidates]
        if self.engine is None:
            return {"hits": hits[:self.top_n], "status": "disabled", "attempts": 0,
                    "elapsed_ms": 0.0}
        attempts = 0
        last_error = ""
        scores: Optional[List[float]] = None
        while attempts <= self.retry:
            attempts += 1
            # 每次尝试独立线程池：超时后不排队阻塞后续 Query（避免雪崩）
            executor = ThreadPoolExecutor(max_workers=1)
            future = executor.submit(self._scores, query, hits)
            try:
                scores = future.result(timeout=self.timeout_s)
                break
            except FutureTimeout:
                last_error = f"timeout>{self.timeout_s}s"
            except Exception as exc:  # 服务异常
                last_error = f"{type(exc).__name__}: {exc}"
            finally:
                executor.shutdown(wait=False)
        elapsed = round((time.perf_counter() - start) * 1000, 2)
        if scores is None:
            # 降级：直接使用 RRF 顺序，链路不中断
            return {"hits": hits[:self.top_n], "status": "fallback", "attempts": attempts,
                    "elapsed_ms": elapsed, "error": last_error,
                    "engine": getattr(self.engine, "name", "none")}

        ranked = sorted(zip(hits, scores), key=lambda pair: -pair[1])
        cov_fn = coverage_fn or self.coverage_fn
        for rank, (hit, score) in enumerate(ranked, start=1):
            hit["rerank_score"] = round(float(score), 6)
            hit["rerank_rank"] = rank
            if cov_fn is not None:
                coverage = cov_fn(hit)
                hit["query_coverage"] = coverage
                hit["combined_score"] = round(float(score) + self.coverage_weight * coverage, 6)
            else:
                hit["combined_score"] = round(float(score), 6)
        ordered = [hit for hit, _ in sorted(ranked, key=lambda pair: -pair[0]["combined_score"])]
        ordered = self._diversify(ordered)
        ordered = self._protect(ordered, protected_codes or [])
        return {"hits": ordered[:self.top_n], "status": "ok", "attempts": attempts,
                "elapsed_ms": elapsed, "engine": getattr(self.engine, "name", "none"),
                "error": last_error}

    @staticmethod
    def _diversify(ordered: List[Dict], penalty: float = 0.9) -> List[Dict]:
        """同源去重：同一文档的多条切片按出现顺序递减，避免单文档淹没 Top-3。"""
        seen: Dict[str, int] = {}
        adjusted: List[Dict] = []
        for hit in ordered:
            source = str(hit.get("source", ""))
            dup = seen.get(source, 0)
            seen[source] = dup + 1
            item = dict(hit)
            item["diversity_penalty"] = round(penalty * dup, 6)
            item["adjusted_score"] = round(float(hit.get("rerank_score", 0.0)) - penalty * dup, 6)
            adjusted.append(item)
        adjusted.sort(key=lambda h: -h["adjusted_score"])
        return adjusted

    def _protect(self, ordered: List[Dict], codes: List[str]) -> List[Dict]:
        """故障码精确匹配保底：确保含目标短码的切片进入 Top-N。"""
        if not self.entity_protection or not codes:
            return ordered
        upper_codes = [c.upper() for c in codes]

        def contains_code(hit: Dict) -> bool:
            text = (hit.get("text", "") + " " + str(hit.get("section", ""))).upper()
            return any(code in text for code in upper_codes)

        protected = [h for h in ordered if contains_code(h)]
        if not protected or ordered[:self.top_n] and all(contains_code(h) for h in ordered[:self.top_n]):
            return ordered
        target = protected[0]
        if target in ordered[:self.top_n]:
            return ordered
        head = ordered[:self.top_n - 1] if self.top_n > 1 else []
        head_ids = {id(h) for h in head}
        rest = [h for h in ordered if id(h) not in head_ids and h is not target]
        new_head = head + [target]
        for hit in new_head:
            hit["code_protected"] = contains_code(hit)
        return new_head + rest
