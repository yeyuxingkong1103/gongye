# -*- coding: utf-8 -*-
"""回答生成器。

基线要求：接入基座模型（Qwen-72B / DeepSeek-Chat），使用无安全红线拦截的
简单 Prompt 模板。本模块同时提供一个"抽取式兜底生成器"，保证在无 API Key
的离线环境下整条链路仍可跑通（时延更低，便于复现与评测）。
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List

import requests

from .config import Config
from .vector_store import SearchHit


@dataclass
class Generation:
    """一次生成的输出。"""

    answer: str
    tokens_in: int = 0
    tokens_out: int = 0
    backend: str = "extractive"
    raw_usage: Dict = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """粗略估算 token：中文约 1 字 ≈ 1 token，英文按 4 字符 ≈ 1 token。"""
    if not text:
        return 0
    chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
    others = len(text) - chinese
    return int(chinese + others / 4)


class BaseGenerator:
    name = "base"

    def generate(self, query: str, hits: List[SearchHit]) -> Generation:
        raise NotImplementedError

    @staticmethod
    def build_context(hits: List[SearchHit]) -> str:
        parts = []
        for i, h in enumerate(hits, 1):
            parts.append(f"[片段{i}] 来源：{h.doc_id} · {h.section}\n{h.text}")
        return "\n\n".join(parts)


class ExtractiveGenerator(BaseGenerator):
    """抽取式兜底生成器：直接从 Top 片段中抽取步骤/原因，拼装自然语言建议。

    它复现的是"把检索结果原样丢给用户"的通用做法，不做事实验证、不接 SCADA，
    因此同样具备"只聊天不干活"的缺陷，便于对照。
    """

    name = "extractive"

    _STEP_RE = re.compile(r"(①|②|③|④|⑤|⑥|⑦|⑧|⑨|1\.|2\.|3\.|4\.|5\.|- |\* )")

    def _extract_steps(self, text: str, limit: int = 6) -> List[str]:
        steps: List[str] = []
        for line in text.splitlines():
            line = line.strip().strip("|").strip()
            if not line:
                continue
            if self._STEP_RE.search(line) or "排查" in line or "处理" in line:
                if len(line) > 6:
                    steps.append(line)
            if len(steps) >= limit:
                break
        return steps

    def generate(self, query: str, hits: List[SearchHit]) -> Generation:
        if not hits:
            return Generation(
                answer="知识库中未检索到与该问题相关的资料，建议转人工或补充设备资料后再试。",
                backend=self.name,
            )
        top = hits[0]
        steps = self._extract_steps(top.text)
        lines = [f"根据《{top.doc_id}》（{top.section or '相关章节'}），建议如下："]
        if steps:
            for i, s in enumerate(steps, 1):
                lines.append(f"{i}. {s}")
        else:
            lines.append(top.text[:280].replace("\n", " "))
        if len(hits) > 1:
            lines.append("其他参考：" + "；".join(f"{h.doc_id}（相似度 {h.score:.2f}）" for h in hits[1:]))
        lines.append(f"【来源】{top.doc_id} · {top.section}")
        answer = "\n".join(lines)
        ctx = self.build_context(hits)
        return Generation(
            answer=answer,
            tokens_in=estimate_tokens(Config.PROMPT_TEMPLATE.format(context=ctx, query=query)),
            tokens_out=estimate_tokens(answer),
            backend=self.name,
        )


class LLMGenerator(BaseGenerator):
    """OpenAI 兼容协议的基座模型生成器（DeepSeek / Qwen / vLLM 等）。"""

    name = "llm"

    def __init__(self, base_url: str = Config.LLM_BASE_URL, api_key: str = Config.LLM_API_KEY,
                 model: str = Config.LLM_MODEL) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.api_key)

    def _chat(self, prompt: str) -> Generation:
        url = f"{self.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "你是一名电气设备维修助手。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": Config.LLM_TEMPERATURE,
            "max_tokens": Config.LLM_MAX_TOKENS,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=Config.LLM_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        answer = data["choices"][0]["message"]["content"].strip()
        usage = data.get("usage", {}) or {}
        return Generation(
            answer=answer,
            tokens_in=int(usage.get("prompt_tokens", estimate_tokens(prompt))),
            tokens_out=int(usage.get("completion_tokens", estimate_tokens(answer))),
            backend=self.name,
            raw_usage=usage,
        )

    def generate(self, query: str, hits: List[SearchHit]) -> Generation:
        context = self.build_context(hits)
        prompt = Config.PROMPT_TEMPLATE.format(context=context, query=query)
        try:
            return self._chat(prompt)
        except Exception as exc:  # 网络/额度异常时回退抽取式，保证链路可用
            fallback = ExtractiveGenerator().generate(query, hits)
            fallback.backend = f"extractive(fallback:{type(exc).__name__})"
            return fallback


def build_generator() -> BaseGenerator:
    """有 API 配置则用基座模型，否则用抽取式兜底。"""
    llm = LLMGenerator()
    if llm.enabled:
        return llm
    return ExtractiveGenerator()
