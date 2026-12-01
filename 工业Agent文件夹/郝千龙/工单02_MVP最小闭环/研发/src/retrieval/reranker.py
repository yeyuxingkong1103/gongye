# -*- coding: utf-8 -*-
"""Reranker 精排服务（BGE Reranker + 超时/重试/降级）。

工程要求（工单 03-2 任务 3）：
* 超时 3s；最多重试 2 次；
* 仍失败则降级为 RRF 排序，响应标记 ``reranker_status=fallback``；
* 禁止因 Reranker 故障导致检索链路不可用。

说明：CPU 演示环境首次加载 bge-reranker-large 较慢，因此把"模型加载"与
"推理超时"分开计时：加载在初始化阶段完成（不计入 3s 超时），推理严格受控。
"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import List, Tuple

import jieba

from src.core.models import RetrievedChunk

TOKEN_RE = re.compile(r"[A-Za-z0-9\-]+|[\u4e00-\u9fa5]{2,}")


class LexicalReranker:
    """轻量词法精排（离线兜底）：token 重叠 + 短码精确匹配。"""

    backend = "lexical"

    def score(self, query: str, texts: List[str]) -> List[float]:
        q_tokens = set(jieba.lcut(query)) | set(re.findall(r"[A-Za-z0-9\-]+", query.upper()))
        q_codes = set(re.findall(r"(ERR\d{2,3}|QF\d+|KM\d+|BF|SP-[A-Z0-9-]+)", query.upper()))
        scores = []
        for text in texts:
            t_tokens = set(jieba.lcut(text)) | set(re.findall(r"[A-Za-z0-9\-]+", text.upper()))
            overlap = len(q_tokens & t_tokens) / max(1, len(q_tokens))
            codes = q_codes & set(re.findall(r"(ERR\d{2,3}|QF\d+|KM\d+|BF|SP-[A-Z0-9-]+)", text.upper()))
            scores.append(round(overlap + 0.5 * len(codes), 6))
        return scores


class BGEReranker:
    """BGE CrossEncoder 精排。"""

    backend = "bge"

    def __init__(self, model_name: str) -> None:
        import os
        local_only = os.getenv("IA_ALLOW_MODEL_DOWNLOAD", "0") != "1"
        if local_only:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from sentence_transformers import CrossEncoder
        self.model = CrossEncoder(model_name, device="cpu", local_files_only=local_only)

    def score(self, query: str, texts: List[str]) -> List[float]:
        pairs = [[query, t] for t in texts]
        scores = self.model.predict(pairs, show_progress_bar=False)
        return [float(s) for s in scores]


class RerankerService:
    """统一的精排服务：封装降级、超时、重试与状态标记。"""

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.timeout = float(cfg.get("timeout_seconds", 3))
        self.max_retries = int(cfg.get("max_retries", 2))
        self.input_top_n = int(cfg.get("input_top_n", 10))
        self._executor = ThreadPoolExecutor(max_workers=1)
        self.backend = cfg.get("backend", "bge")
        self._impl = None
        self.load_error = ""
        if self.backend == "bge":
            try:
                t0 = time.perf_counter()
                self._impl = BGEReranker(cfg.get("model_name", "BAAI/bge-reranker-large"))
                self.load_ms = round((time.perf_counter() - t0) * 1000, 1)
            except Exception as exc:                      # noqa: BLE001
                self.load_error = f"{type(exc).__name__}: {exc}"
                self._impl = LexicalReranker()
                self.backend = "lexical"
        else:
            self._impl = LexicalReranker()
            self.backend = "lexical"
        # 预热：避免首个请求承担加载/初始化开销
        try:
            self._impl.score("预热", ["预热文本"])
        except Exception:                                 # noqa: BLE001
            pass

    def rerank(self, query: str, candidates: List[RetrievedChunk]) -> Tuple[List[RetrievedChunk], str]:
        """对候选集精排；返回 (排序结果, 状态)。状态：ok / fallback。"""
        if not candidates:
            return [], "ok"
        top = candidates[: self.input_top_n]
        texts = [c.chunk.text for c in top]
        last_error = ""
        for attempt in range(self.max_retries + 1):
            try:
                future = self._executor.submit(self._impl.score, query, texts)
                scores = future.result(timeout=self.timeout)
                for item, score in zip(top, scores):
                    item.rerank_score = score
                    item.score = score
                ranked = sorted(top, key=lambda x: x.rerank_score or 0, reverse=True)
                # 未进入精排的候选排在后面，保持 RRF 原序
                ranked += candidates[self.input_top_n:]
                return ranked, "ok"
            except (FutureTimeout, Exception) as exc:      # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
                time.sleep(0.2 * (attempt + 1))
        # 全部失败：降级为 RRF 结果，并标记 fallback
        self.last_error = last_error
        return candidates, "fallback"

    def stats(self) -> dict:
        return {
            "backend": self.backend,
            "timeout_seconds": self.timeout,
            "max_retries": self.max_retries,
            "load_error": self.load_error,
        }
