"""LLM 客户端。

默认 `mock` 模式：不联网、确定性生成，保证全链路与单元测试可离线运行。
配置 FARMIND_LLM_BASE_URL 后自动切换为 OpenAI 兼容接口（vLLM/Qwen/DeepSeek 均可）。
所有调用统一统计 Token 消耗，供成本治理使用。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .config import Settings, get_settings


@dataclass
class LLMCall:
    """单次 LLM 调用记录。"""
    prompt_tokens: int
    completion_tokens: int
    model: str
    mock: bool
    tag: str = ""

    @property
    def cost_yuan(self) -> float:
        # 示例单价：输入 0.004 元/千 token，输出 0.012 元/千 token
        return self.prompt_tokens / 1000 * 0.004 + self.completion_tokens / 1000 * 0.012


class LLMClient:
    """统一大模型客户端（Mock / OpenAI 兼容双模）。"""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.mock = self.settings.mock_mode or not self.settings.llm_base_url
        self.model = self.settings.llm_model
        self.calls: List[LLMCall] = []
        self._client = None
        if not self.mock:
            self._init_openai()

    def _init_openai(self) -> None:
        """按需初始化 OpenAI 兼容客户端（延迟到真正使用）。"""
        try:
            from openai import OpenAI
            self._client = OpenAI(
                base_url=self.settings.llm_base_url,
                api_key=self.settings.llm_api_key or "EMPTY",
            )
        except Exception:
            self.mock = True  # 依赖缺失时回退 Mock，保证可用

    # ---------- Token 估算 ----------
    @staticmethod
    def count_tokens(text: str) -> int:
        """近似 token 计数：中文按字、英文按 4 字符 1 token。"""
        if not text:
            return 0
        cjk = len(re.findall(r"[一-鿿]", text))
        other = len(text) - cjk
        return int(cjk + other / 4) + 1

    def _record(self, prompt: str, completion: str, tag: str) -> None:
        self.calls.append(LLMCall(
            prompt_tokens=self.count_tokens(prompt),
            completion_tokens=self.count_tokens(completion),
            model=self.model, mock=self.mock, tag=tag,
        ))

    # ---------- 生成 ----------
    def generate(self, prompt: str, system: str = "", tag: str = "", **kwargs: Any) -> str:
        """文本生成。Mock 模式下走确定性模板。"""
        if self.mock:
            text = self._mock_generate(prompt, system)
        else:
            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})
            resp = self._client.chat.completions.create(
                model=self.model, messages=messages,
                temperature=kwargs.get("temperature", 0.2),
                max_tokens=kwargs.get("max_tokens", 1024),
            )
            text = resp.choices[0].message.content or ""
        self._record(prompt + system, text, tag)
        return text

    def generate_json(self, prompt: str, system: str = "", tag: str = "", **kwargs: Any) -> Dict[str, Any]:
        """受约束的 JSON 生成；解析失败时返回空字典，由调用方兜底。"""
        raw = self.generate(prompt + "\n只输出JSON，不要额外解释。", system=system, tag=tag, **kwargs)
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            return {}
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}

    def _mock_generate(self, prompt: str, system: str) -> str:
        """Mock 生成：从 Prompt 中抽取背景与问题，给出结构化占位回答。

        这不是简单的固定回显，而是尽量用检索到的上下文组织回答，使
        MVP 的白盒演示与 Badcase 抓包具备可比较的合理性。
        """
        context = ""
        query = ""
        m_ctx = re.search(r"背景知识[：:]\s*(.*?)用户问题", prompt, re.S)
        if m_ctx:
            context = m_ctx.group(1).strip()
        m_q = re.search(r"用户问题[：:]\s*(.*)", prompt, re.S)
        if m_q:
            query = m_q.group(1).strip()
        if not query:
            query = prompt[:80]

        # 取上下文前 160 字作为依据摘要
        evidence = context[:160].replace("\n", " ")
        codes = re.findall(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*", query)
        code_str = "、".join(sorted(set(codes))) if codes else "相关部件"
        return (
            f"根据知识库检索结果，针对「{query[:40]}」的排查建议如下：\n"
            f"1. 先核对故障代码 {code_str} 对应的保护动作与停送电状态；\n"
            f"2. 依据检索到的规程/案例执行停电、验电、放电、挂牌上锁（LOTO）后再测量；\n"
            f"3. 参考依据：{evidence}...\n"
            f"（说明：当前为 Mock 推理，结论以现场实测与专家复核为准。）"
        )

    # ---------- 成本统计 ----------
    def cost_report(self) -> dict:
        """汇总 Token 与成本，支持按 tag 分组。"""
        total_in = sum(c.prompt_tokens for c in self.calls)
        total_out = sum(c.completion_tokens for c in self.calls)
        by_tag: Dict[str, int] = {}
        for c in self.calls:
            by_tag[c.tag or "default"] = by_tag.get(c.tag or "default", 0) + c.prompt_tokens + c.completion_tokens
        return {
            "calls": len(self.calls),
            "prompt_tokens": total_in,
            "completion_tokens": total_out,
            "total_tokens": total_in + total_out,
            "cost_yuan": round(sum(c.cost_yuan for c in self.calls), 6),
            "by_tag": by_tag,
            "mock": self.mock,
        }
