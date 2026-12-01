# -*- coding: utf-8 -*-
"""LLM 抽象：离线 MockLLM（规则推理）+ 可选 OpenAI 兼容 / vLLM 结构化输出。

* 无 API Key 时，Agent 仍可完整运行：MockLLM 只依据证据草稿组织六字段 JSON，
  不编造测点/库存；所有结果带 ``llm_backend=mock``，供验收时区分。
* 配置 ``WO033_LLM_BACKEND=openai`` 后走 OpenAI 兼容接口；设置
  ``WO033_LLM_GUIDED=1`` 时携带 ``response_format=json_schema``（vLLM guided
  decoding 等价能力），失败自动降级为普通 JSON 模式并记录。

MockLLM 的规则实现已拆分到 ``llm_mock.py``，本文件只保留抽象与真实模型接入。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

import httpx

from .config import CONFIG
from .llm_mock import MockLLM
from .utils import count_tokens

__all__ = ["LLMResponse", "BaseLLM", "MockLLM", "OpenAICompatibleLLM", "build_llm"]


@dataclass
class LLMResponse:
    """一次模型调用的统一返回：结构化数据 + Token/时延/后端标识。"""

    data: Dict
    text: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    backend: str = "mock"
    guided: bool = False
    calls: int = 1
    latency_ms: float = 0.0
    meta: Dict = field(default_factory=dict)


class BaseLLM:
    """LLM 统一接口；MockLLM 与真实模型均实现 ``generate``。"""

    name = "base"

    def generate(self, context: Dict, prompt: str = "",
                 schema: Optional[Dict] = None) -> LLMResponse:
        raise NotImplementedError


class OpenAICompatibleLLM(BaseLLM):
    """OpenAI 兼容端点（vLLM / Ollama / 云 API）。"""

    name = "openai-compatible"

    def __init__(self) -> None:
        self.base_url = CONFIG.LLM_BASE_URL.rstrip("/")
        self.headers = {"Content-Type": "application/json"}
        if CONFIG.LLM_API_KEY:
            self.headers["Authorization"] = f"Bearer {CONFIG.LLM_API_KEY}"

    def generate(self, context: Dict, prompt: str = "",
                 schema: Optional[Dict] = None) -> LLMResponse:
        if not self.base_url:
            raise RuntimeError("WO033_LLM_BASE_URL 未配置")
        user = json.dumps(context, ensure_ascii=False, default=str)
        payload: Dict = {
            "model": CONFIG.LLM_MODEL, "temperature": 0,
            "messages": [{"role": "system", "content": prompt or "输出诊断 JSON"},
                         {"role": "user", "content": user}],
        }
        if CONFIG.LLM_GUIDED and schema:
            payload["response_format"] = {"type": "json_schema",
                                          "json_schema": {"name": "diagnosis", "schema": schema,
                                                          "strict": True}}
        started = time.perf_counter()
        with httpx.Client(timeout=CONFIG.LLM_TIMEOUT_S) as client:
            resp = client.post(f"{self.base_url}/chat/completions", headers=self.headers,
                               json=payload)
            if resp.status_code >= 400 and "response_format" in payload:
                payload.pop("response_format", None)
                resp = client.post(f"{self.base_url}/chat/completions", headers=self.headers,
                                   json=payload)
            resp.raise_for_status()
            body = resp.json()
        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        data = json.loads(re.sub(r"```(?:json)?|```", "", text).strip())
        return LLMResponse(data=data, text=text,
                           input_tokens=int(usage.get("prompt_tokens", count_tokens(user))),
                           output_tokens=int(usage.get("completion_tokens", count_tokens(text))),
                           model=CONFIG.LLM_MODEL, backend="openai-compatible",
                           guided="response_format" in payload, calls=1,
                           latency_ms=round((time.perf_counter() - started) * 1000, 2),
                           meta={"endpoint": self.base_url})


def build_llm(backend: Optional[str] = None) -> BaseLLM:
    """按配置选择模型后端；未配置端点时回落到确定性 MockLLM。"""
    backend = (backend or CONFIG.LLM_BACKEND).lower()
    if backend in {"openai", "vllm"} and CONFIG.LLM_BASE_URL:
        return OpenAICompatibleLLM()
    return MockLLM()
