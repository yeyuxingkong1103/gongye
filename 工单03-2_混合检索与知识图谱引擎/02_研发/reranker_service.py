#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 任务3 —— Reranker 精排、故障码保护与超时降级。
职责：BGE Reranker 替身精排 Top-3、故障码精确匹配保护、
      Timeout=3s / Retry≤2 / 失败降级 RRF(reranker_status=fallback)、全程日志。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
=============================================================================
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from demo_data import KnowledgeBase
from mock_stores import MockReranker

# 全过程日志：INFO 落文件，控制台只显示 WARNING 以上（避免批量评测刷屏）
logger = logging.getLogger("reranker_service")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(message)s")
    _console = logging.StreamHandler()
    _console.setLevel(logging.WARNING)
    _console.setFormatter(_fmt)
    logger.addHandler(_console)
    _log_dir = Path(__file__).resolve().parent / "logs"
    _log_dir.mkdir(exist_ok=True)
    _file = logging.FileHandler(_log_dir / "reranker.log", encoding="utf-8")
    _file.setLevel(logging.INFO)
    _file.setFormatter(_fmt)
    logger.addHandler(_file)


@dataclass
class RerankResult:
    """精排结果：Top-3、状态、尝试次数、耗时与日志。"""
    top3: list[dict[str, Any]] = field(default_factory=list)
    reranker_status: str = "ok"
    attempts: int = 0
    latency_ms: float = 0.0
    logs: list[str] = field(default_factory=list)


class RerankerService:
    """重排服务：精排 + 保护 + 超时重试降级。

    降级保证：Reranker 故障时直接按 RRF 分数排序，检索链路不中断。
    """

    EXACT_CODE_BONUS = 0.50       # 故障码精确匹配保护分
    CODE_RE = re.compile(r"ERR\d{2}|(KM|QF)\d|BF|HD\d{3,4}", re.I)

    def __init__(self, kb: KnowledgeBase, reranker: MockReranker | None = None,
                 timeout: float = 3.0, max_retry: int = 2) -> None:
        self.kb = kb
        self.reranker = reranker or MockReranker()
        self.timeout = timeout
        self.max_retry = max_retry

    # ------------------------------------------------------------------
    async def _call_with_retry(self, query: str, text: str) -> tuple[float, int]:
        """带超时与有限重试的打分调用；返回(分数, 实际尝试次数)。"""
        attempts = 0
        last_err: Exception | None = None
        for attempt in range(1, self.max_retry + 2):
            attempts = attempt
            try:
                score = await asyncio.wait_for(
                    self.reranker.score(query, text), timeout=self.timeout)
                logger.info("Reranker 第%d次调用成功, score=%.4f", attempt, score)
                return score, attempts
            except (TimeoutError, asyncio.TimeoutError) as exc:
                last_err = exc
                logger.warning("Reranker 第%d次超时(%.1fs): %s", attempt,
                               self.timeout, exc)
            except Exception as exc:                 # noqa: BLE001 - 降级需捕获所有异常
                last_err = exc
                logger.warning("Reranker 第%d次异常: %s", attempt, exc)
        raise RuntimeError(f"Reranker 重试{self.max_retry}次后仍失败: {last_err}")

    # ------------------------------------------------------------------
    def exact_code_protect(self, query: str, chunk_id: str) -> float:
        """故障码精确匹配保护：Query 中的代码命中候选则加分，误配则扣分。"""
        q_codes = {x.upper() for x in self.CODE_RE.findall(query)}
        if not q_codes:
            return 0.0
        c = self.kb.get_chunk(chunk_id)
        if not c:
            return 0.0
        c_codes = {x.upper() for x in
                   (c.fault_codes + c.components + c.spares + [c.title])}
        matched = q_codes & c_codes
        if matched:
            return self.EXACT_CODE_BONUS
        # 候选含同类代码但不属于 Query：抑制，防止 ERR02 盖过 ERR04
        if any(x.upper().startswith("ERR") for x in c_codes) and \
           any(x.upper().startswith("ERR") for x in q_codes):
            return -self.EXACT_CODE_BONUS
        return 0.0

    # ------------------------------------------------------------------
    async def rerank(self, query: str, candidates: list[dict[str, Any]],
                     topk: int = 3) -> RerankResult:
        """对 RRF 候选精排，输出 Top-3；异常自动降级为 RRF 排序。"""
        t0 = time.perf_counter()
        result = RerankResult()
        # 先按 RRF 截断到 15 条，控制 Reranker 的 Token 成本
        pool = candidates[:15]
        try:
            scored: list[dict[str, Any]] = []
            for item in pool:
                score, attempts = await self._call_with_retry(
                    query, f"{item['title']} {item['content']}")
                result.attempts = max(result.attempts, attempts)
                protect = self.exact_code_protect(query, item["chunk_id"])
                final = score + protect + min(item.get("rrf_score", 0) * 10, 0.1)
                scored.append({**item, "rerank_score": round(final, 4),
                               "code_protect": protect})
            result.top3 = sorted(scored, key=lambda x: x["rerank_score"],
                                 reverse=True)[:topk]
            result.reranker_status = "ok"
            result.logs.append("Reranker 精排成功")
        except RuntimeError as exc:
            result.reranker_status = "fallback"
            result.attempts = self.max_retry + 1   # 记录实际尝试次数供审计
            result.top3 = [{**item, "rerank_score": item.get("rrf_score", 0),
                            "code_protect": 0.0}
                           for item in pool[:topk]]
            result.logs.append(f"降级为RRF排序: {exc}")
            logger.error("Reranker 不可用，已降级为 RRF 排序")
        result.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return result

    def rerank_sync(self, query: str, candidates: list[dict[str, Any]],
                    topk: int = 3) -> RerankResult:
        """同步入口。"""
        return asyncio.run(self.rerank(query, candidates, topk))
