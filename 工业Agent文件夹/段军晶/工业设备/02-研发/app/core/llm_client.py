# -*- coding: utf-8 -*-
"""
大模型调用与成本治理模块
------------------------
- OpenAICompatLLM：对接 vLLM / DeepSeek / Qwen 等 OpenAI 兼容服务，生产环境使用。
- MockLLM：离线规则引擎，在无模型服务时保证全链路可运行（输出标注"离线模拟"）。
- LLMService：统一门面，负责 Prompt 前缀缓存、语义缓存、Token 计量、成本估算与压缩。

说明：诊断结论本身由 Agent 依据检索证据规则化生成，LLM 仅用于自然语言润色与裁判式评测，
因此 Mock 模式不会影响诊断证据链与安全校验的正确性。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import HybridCache

# 价格按"元/千 Token"估算，仅用于成本报表（可通过环境变量校准）
PRICE_INPUT_PER_1K = 0.004
PRICE_OUTPUT_PER_1K = 0.012


@dataclass
class LLMResponse:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    cached: bool = False
    model: str = "mock"

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text, "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens, "total_tokens": self.total_tokens,
            "latency_ms": round(self.latency_ms, 1), "cached": self.cached, "model": self.model,
        }


def estimate_tokens(text: str) -> int:
    """中文按 1.6 字/Token 粗估，英文按 4 字符/Token，用于无 tokenizer 的成本统计。"""
    if not text:
        return 0
    chinese = len(re.findall(r"[\u4e00-\u9fa5]", text))
    others = len(text) - chinese
    return max(1, int(chinese / 1.6 + others / 4))


class BaseLLM:
    """模型后端抽象基类。"""

    name = "base"

    def generate(self, system: str, user: str, temperature: float = 0.1,
                 max_tokens: int = 512) -> LLMResponse:
        raise NotImplementedError


class MockLLM(BaseLLM):
    """离线确定性模型：从 Prompt 中抽取背景知识与问题，拼装成结构清晰的维修建议。"""

    name = "mock-rule-llm"

    def generate(self, system: str, user: str, temperature: float = 0.1,
                 max_tokens: int = 512) -> LLMResponse:
        started = time.perf_counter()
        context = self._extract_block(user, "背景知识")
        question = self._extract_block(user, "用户问题") or user[:120]
        evidence_lines = [ln.strip() for ln in context.splitlines() if ln.strip()][:8]
        # 识别故障码与安全条款，保证输出中保留关键工业短码
        codes = re.findall(r"\b(?:ERR\d{2}|KM\d+|QF\d+|BF|FR\d+|SP-[A-Z0-9-]+)\b", context)
        codes = list(dict.fromkeys(codes))[:6]
        safety = [ln for ln in evidence_lines if ("LOTO" in ln or "停电" in ln or "验电" in ln
                                                   or "挂牌" in ln or "放电" in ln)]
        steps = [ln for ln in evidence_lines if re.match(r"^[①②③④⑤⑥⑦⑧⑨⑩\d]", ln)]
        answer_parts: List[str] = []
        answer_parts.append("【故障研判】")
        answer_parts.append(f"问题：{question.strip()[:160]}")
        if codes:
            answer_parts.append(f"识别到工业代码：{', '.join(codes)}，请以知识库原文与现场实测为准。")
        if safety:
            answer_parts.append("【安全前置】")
            answer_parts.append("1. " + safety[0][:180])
            answer_parts.append("2. 未经停电、验电、放电、接地与挂牌上锁，禁止开柜作业（依据《电气安全红线十条》）。")
        answer_parts.append("【排查步骤】")
        if steps:
            for idx, step in enumerate(steps[:4], start=1):
                answer_parts.append(f"{idx}. {step[:200]}")
        else:
            answer_parts.append("1. 核对设备铭牌与故障代码，确认报警来源与复位条件。")
            answer_parts.append("2. 按点检标准测量三相电流、母线电压与绝缘电阻，记录实测值。")
            answer_parts.append("3. 依据历史案例与厂内规程逐项排除，禁止盲目强送电。")
        answer_parts.append("【依据来源】")
        if evidence_lines:
            answer_parts.append(evidence_lines[0][:200])
        answer_parts.append("注：当前为离线模拟生成，用于链路演示；接入本地 vLLM 后由模型生成。")
        text = "\n".join(answer_parts)
        prompt_tokens = estimate_tokens(system + user)
        completion_tokens = estimate_tokens(text)
        return LLMResponse(text=text[: max(200, max_tokens * 3)], prompt_tokens=prompt_tokens,
                           completion_tokens=completion_tokens,
                           latency_ms=(time.perf_counter() - started) * 1000,
                           model=self.name)

    @staticmethod
    def _extract_block(text: str, marker: str) -> str:
        """从模板 Prompt 中提取指定标记后的内容。"""
        pattern = rf"{marker}[：:]\s*(.*?)(?=\n[【\w][^\n]*[：:]|\Z)"
        match = re.search(pattern, text, re.S)
        return match.group(1).strip() if match else ""


class OpenAICompatLLM(BaseLLM):
    """OpenAI 协议客户端（vLLM / DeepSeek / Qwen 均可），内建超时与一次重试。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.name = settings.llm_model
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.llm_api_key
        self.timeout = settings.llm_timeout

    def generate(self, system: str, user: str, temperature: float = 0.1,
                 max_tokens: int = 512) -> LLMResponse:
        import httpx

        started = time.perf_counter()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.name,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        last_error: Optional[Exception] = None
        for attempt in range(2):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(f"{self.base_url}/chat/completions",
                                       headers=headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                text = data["choices"][0]["message"]["content"]
                usage = data.get("usage", {})
                return LLMResponse(
                    text=text,
                    prompt_tokens=int(usage.get("prompt_tokens") or estimate_tokens(system + user)),
                    completion_tokens=int(usage.get("completion_tokens") or estimate_tokens(text)),
                    latency_ms=(time.perf_counter() - started) * 1000,
                    model=self.name,
                )
            except Exception as exc:  # noqa: BLE001 - 需要捕获网络类异常后降级
                last_error = exc
                time.sleep(0.2 * (attempt + 1))
        # 模型服务不可用时降级离线规则，保证业务不中断
        fallback = MockLLM().generate(system, user, temperature, max_tokens)
        fallback.model = f"{self.name}->fallback-mock"
        fallback.latency_ms = (time.perf_counter() - started) * 1000
        fallback.text += f"\n（模型服务不可用，已降级离线规则：{type(last_error).__name__}）"
        return fallback


class PromptCompressor:
    """轻量 Prompt 压缩器：删除冗余语气词/重复空行，强制保留代码、参数与安全条款。"""

    PROTECT = re.compile(r"(ERR\d{2}|KM\d+|QF\d+|LOTO|停电|验电|放电|接地|挂牌|MΩ|V|℃|A\b)")

    def compress(self, text: str, max_chars: int = 2400) -> str:
        lines = [ln.strip() for ln in text.splitlines()]
        kept: List[str] = []
        seen = set()
        for line in lines:
            if not line:
                continue
            if line in seen:
                continue
            # 去除"您好/请帮我/谢谢"等无信息量前缀，但保留含工业代码/安全词的句子
            if len(line) < 12 and not self.PROTECT.search(line):
                continue
            seen.add(line)
            kept.append(line)
        result = "\n".join(kept)
        return result[:max_chars]

    @staticmethod
    def token_stats(before: str, after: str) -> Dict[str, Any]:
        b, a = estimate_tokens(before), estimate_tokens(after)
        return {
            "before_tokens": b, "after_tokens": a,
            "saved_tokens": max(0, b - a),
            "compress_rate": round(1 - a / b, 4) if b else 0.0,
        }


class LLMService:
    """模型服务统一门面：缓存、计量、成本与压缩都在此收口。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.settings = settings
        self.backend: BaseLLM = (
            OpenAICompatLLM() if settings.llm_mode.lower() == "openai" else MockLLM()
        )
        self.cache = HybridCache("llm")
        self.compressor = PromptCompressor()
        self._metrics = {"calls": 0, "cache_hits": 0, "prompt_tokens": 0,
                         "completion_tokens": 0, "latency_ms": 0.0}

    def generate(self, system: str, user: str, cache_key: Optional[str] = None,
                 temperature: Optional[float] = None,
                 max_tokens: Optional[int] = None) -> LLMResponse:
        settings = self.settings
        temperature = settings.llm_temperature if temperature is None else temperature
        max_tokens = settings.llm_max_tokens if max_tokens is None else max_tokens
        key = cache_key or self._key(system, user)
        if settings.enable_cache:
            cached = self.cache.get(key)
            if cached:
                self._metrics["calls"] += 1
                self._metrics["cache_hits"] += 1
                self.cache.stats.saved_tokens += int(cached.get("total_tokens", 0))
                return LLMResponse(text=cached["text"], prompt_tokens=0,
                                   completion_tokens=0, cached=True,
                                   model=cached.get("model", self.backend.name))
        result = self.backend.generate(system, user, temperature, max_tokens)
        self._metrics["calls"] += 1
        self._metrics["prompt_tokens"] += result.prompt_tokens
        self._metrics["completion_tokens"] += result.completion_tokens
        self._metrics["latency_ms"] += result.latency_ms
        if settings.enable_cache and not result.cached:
            self.cache.set(key, {"text": result.text, "total_tokens": result.total_tokens,
                                 "model": result.model})
        return result

    def _key(self, system: str, user: str) -> str:
        raw = f"{self.settings.llm_model}|{system}|{user}"
        return "llm:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def cost_report(self) -> Dict[str, Any]:
        prompt_cost = self._metrics["prompt_tokens"] / 1000 * PRICE_INPUT_PER_1K
        completion_cost = self._metrics["completion_tokens"] / 1000 * PRICE_OUTPUT_PER_1K
        calls = max(1, self._metrics["calls"])
        return {
            **{k: (round(v, 2) if isinstance(v, float) else v)
               for k, v in self._metrics.items()},
            "avg_latency_ms": round(self._metrics["latency_ms"] / calls, 1),
            "cache_hit_rate": round(self._metrics["cache_hits"] / calls, 4),
            "cost_cny": round(prompt_cost + completion_cost, 6),
            "cache": self.cache.snapshot(),
            "backend": self.backend.name,
            "mode": self.settings.llm_mode,
        }

    def health(self) -> Dict[str, Any]:
        return {"mode": self.settings.llm_mode, "model": self.backend.name,
                "reachable": True, "cache_backend": self.cache.stats.backend}


_LLM_SINGLETON: Optional[LLMService] = None


def get_llm() -> LLMService:
    """全局共享 LLM 服务（进程级单例）。"""
    global _LLM_SINGLETON
    if _LLM_SINGLETON is None:
        _LLM_SINGLETON = LLMService()
    return _LLM_SINGLETON


def json_dumps(data: Any) -> str:
    """统一 JSON 序列化，避免中文被转义。"""
    return json.dumps(data, ensure_ascii=False)
