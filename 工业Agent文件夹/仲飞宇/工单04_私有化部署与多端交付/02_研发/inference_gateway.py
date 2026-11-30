#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：本地 vLLM 推理网关。提供 OpenAI 兼容 /v1/chat/completions 代理、
中心-边缘路由、Redis 结果缓存（内存模拟）、Token 成本计量与缓存降本统计。
外联红线由 ConfigProvider.assert_no_external_api() 强制校验。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

from config import ConfigProvider, MODELS
from model_selector import ModelSelector


@dataclass
class InferenceResult:
    """一次推理的结构化结果。"""

    answer: str
    model: str
    route_reason: str
    cache_hit: bool
    usage: dict[str, int]
    cost: float
    saved_cost: float
    latency_ms: float

    def as_dict(self) -> dict[str, Any]:
        """转为 API 响应字典。"""
        return {
            "answer": self.answer, "model": self.model,
            "route_reason": self.route_reason, "cache_hit": self.cache_hit,
            "usage": self.usage, "cost": round(self.cost, 6),
            "saved_cost": round(self.saved_cost, 6),
            "latency_ms": round(self.latency_ms, 2),
        }


class InferenceGateway:
    """推理网关：统一入口，完成红线校验 → 路由 → 缓存 → 推理 → 计量。

    缓存用注入的 dict 模拟 Redis（生产替换为 Redis 客户端即可）；
    无 GPU 时用演示答案，保证全流程可运行、可测试。
    """

    def __init__(self, selector: ModelSelector | None = None,
                 config: ConfigProvider | None = None,
                 cache_store: dict[str, dict[str, Any]] | None = None) -> None:
        """初始化网关，可注入选择器、配置与缓存后端。"""
        self.selector = selector or ModelSelector()
        self.config = config or ConfigProvider()
        self.cache = cache_store if cache_store is not None else {}
        self.edge_healthy = True          # 边缘健康检查状态，失败时自动降级
        self.call_count = 0
        self.cache_hits = 0
        self.total_cost = 0.0
        self.total_saved = 0.0
        self.records: list[dict[str, Any]] = []

    @staticmethod
    def cache_key(query: str, max_tokens: int) -> str:
        """按查询文本与最大 Token 生成稳定缓存键（SHA256）。"""
        raw = json.dumps({"q": query, "mt": max_tokens}, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def _estimate_tokens(self, text: str) -> int:
        """演示用 Token 估算：中文约 1.5 字符/Token。"""
        return max(1, int(len(text) / 1.5))

    def _mock_answer(self, model: str, query: str) -> str:
        """生成演示答案；保留 ERR04 等短代码，确保量化保真演示不丢失。"""
        return (f"[{model}] 诊断结论：候选根因为主起升变频器 IGBT 模块过温（ERR04），"
                f"建议检查冷却风道与温度传感参数。针对「{query[:20]}」给出维修步骤与备件清单。")

    def infer(self, query: str, request_id: str, context: dict[str, Any] | None = None,
              max_tokens: int = 1024, temperature: float = 0.2) -> dict[str, Any]:
        """完整推理链路：红线校验 → 缓存查询 → 路由 → 生成 → 计量。"""
        start = time.perf_counter()
        # 数据不出内网红线先于任何推理动作校验
        self.config.assert_no_external_api()
        self.call_count += 1
        key = self.cache_key(query, max_tokens)
        hit = key in self.cache
        decision = self.selector.route(query, context, self.edge_healthy, hit)

        if hit:
            self.cache_hits += 1
            cached = dict(self.cache[key])
            cached["cache_hit"] = True
            cached["route_reason"] = "命中结果缓存，跳过推理"
            cached["latency_ms"] = round((time.perf_counter() - start) * 1000, 3)
            self.records.append({"request_id": request_id, "cache_hit": True, "cost": 0.0})
            return cached

        spec = MODELS[decision.model]
        prompt_tokens = self._estimate_tokens(query)
        completion_tokens = min(max_tokens, max(32, prompt_tokens // 2))
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                 "total_tokens": prompt_tokens + completion_tokens}
        cost = usage["total_tokens"] / 1000.0 * spec.price_per_1k
        # 节省额 = 若全部由中心 72B 处理的成本 - 实际成本
        center_price = MODELS["qwen72b-center"].price_per_1k
        saved = max(0.0, usage["total_tokens"] / 1000.0 * center_price - cost)

        result = InferenceResult(
            answer=self._mock_answer(decision.model, query), model=decision.model,
            route_reason=decision.reason, cache_hit=False, usage=usage,
            cost=cost, saved_cost=saved,
            latency_ms=(time.perf_counter() - start) * 1000,
        )
        # 写入缓存（生产为 Redis SETEX，带 TTL）
        self.cache[key] = result.as_dict()
        self.total_cost += cost
        self.total_saved += saved
        self.records.append({"request_id": request_id, "cache_hit": False,
                             "model": decision.model, "cost": cost, "saved": saved})
        return result.as_dict()

    def chat_completions(self, payload: dict[str, Any]) -> dict[str, Any]:
        """OpenAI 兼容入口：把 messages 拼接后调用 infer，返回标准响应体。"""
        messages = payload.get("messages", [])
        query = " ".join(str(m.get("content", "")) for m in messages)
        model = payload.get("model", "qwen72b-center")
        r = self.infer(query, str(payload.get("request_id", "chatcmpl-demo")),
                       max_tokens=int(payload.get("max_tokens", 1024)),
                       temperature=float(payload.get("temperature", 0.2)))
        return {
            "id": "chatcmpl-" + hashlib.md5(query.encode("utf-8")).hexdigest()[:8],
            "object": "chat.completion", "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": r["answer"]},
                         "finish_reason": "stop"}],
            "usage": r["usage"],
        }

    def health(self) -> dict[str, Any]:
        """健康检查：返回网关状态、缓存条目数与边缘健康标志。"""
        return {"status": "healthy", "cached_entries": len(self.cache),
                "edge_healthy": self.edge_healthy, "calls": self.call_count}

    def stats(self) -> dict[str, Any]:
        """统计缓存命中率与累计成本/节省额，供监控面板使用。"""
        hit_rate = self.cache_hits / self.call_count if self.call_count else 0.0
        return {"total_requests": self.call_count, "cache_hits": self.cache_hits,
                "hit_rate": round(hit_rate, 4), "total_cost": round(self.total_cost, 6),
                "total_saved": round(self.total_saved, 6)}
