# -*- coding: utf-8 -*-
"""
生成模块（MVP 简单 Prompt + 无安全拦截）
=======================================
工单02 指定的基线 Prompt：

    你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。
    背景知识：{context}
    用户问题：{query}
    请给出清晰的排查与维修步骤：

注意：该 Prompt **不含任何安全红线约束**，也不要求结构化输出——这是故意保留的缺陷。

两种生成后端：
    - OpenAICompatGenerator：接 Qwen-72B / DeepSeek-Chat 等 OpenAI 兼容接口（生产/答辩演示）；
    - OfflineTemplateGenerator：离线兜底，严格从召回片段抽取步骤拼装答案。
      它不是"假装调用大模型"，而是把"检索到什么就答什么"这一 MVP 行为显式化，
      因此检索错了答案就会错，Badcase 可被完整复现。
"""
import re
from dataclasses import dataclass
from typing import List

from .config import SETTINGS
from .token_utils import estimate_tokens
from .vector_store import SearchHit

# 工单02 明确给定的 Prompt 模板（未做任何安全增强）
PROMPT_TEMPLATE = (
    "你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。\n"
    "背景知识：{context}\n"
    "用户问题：{query}\n"
    "请给出清晰的排查与维修步骤："
)


@dataclass
class GeneratedAnswer:
    """一次生成的完整结果，供白盒视图与评测脚本消费。"""
    text: str
    prompt_tokens: int
    completion_tokens: int
    mode: str

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class BaseGenerator:
    """生成器抽象基类。"""
    mode = "base"

    def build_context(self, hits: List[SearchHit]) -> str:
        """把 Top-K 片段拼成背景知识（带来源标题，模拟常见 RAG 拼接方式）。"""
        blocks = []
        for i, hit in enumerate(hits, start=1):
            blocks.append("【片段%d｜来源：%s｜相似度%.2f】\n%s"
                          % (i, hit.chunk.source, hit.score, hit.chunk.text.strip()))
        return "\n\n".join(blocks)

    def generate(self, query: str, hits: List[SearchHit]) -> GeneratedAnswer:
        raise NotImplementedError


class OpenAICompatGenerator(BaseGenerator):
    """OpenAI 兼容接口生成器（Qwen / DeepSeek / vLLM 均可）。"""
    mode = "api"

    def __init__(self):
        from openai import OpenAI

        self.client = OpenAI(base_url=SETTINGS.llm_base_url, api_key=SETTINGS.llm_api_key)
        self.model = SETTINGS.llm_model

    def generate(self, query: str, hits: List[SearchHit]) -> GeneratedAnswer:
        prompt = PROMPT_TEMPLATE.format(context=self.build_context(hits), query=query)
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=SETTINGS.max_answer_tokens,
        )
        text = resp.choices[0].message.content or ""
        usage = getattr(resp, "usage", None)
        pt = usage.prompt_tokens if usage else estimate_tokens(prompt)
        ct = usage.completion_tokens if usage else estimate_tokens(text)
        return GeneratedAnswer(text=text, prompt_tokens=pt, completion_tokens=ct, mode=self.mode)


class OfflineTemplateGenerator(BaseGenerator):
    """离线模板生成器：把召回片段里的"步骤型内容"抽出来拼成答案。

    抽取优先级：
        1. 「排查步骤」「处理方案」行；
        2. 含 ①②③④⑤ 的要点句；
        3. Markdown 表格行（原样保留，正好暴露"表格被切碎"的缺陷）；
        4. 都没有 → 输出通用闲聊式建议（对应缺陷三：数据孤岛，只能答不能做）。
    """
    mode = "offline-template"

    _STEP_KEYS = ("排查步骤", "处理方案", "抢修步骤", "处置", "步骤", "措施")
    _CIRCLED = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")

    def _extract_points(self, text: str) -> List[str]:
        """从单个片段中抽取可执行要点（最多 4 条）。"""
        points: List[str] = []
        for raw in text.splitlines():
            line = raw.strip().lstrip("-*• ").strip()
            if not line:
                continue
            if any(key in line for key in self._STEP_KEYS):
                # "排查步骤：①测电压；②测绝缘" → 去掉字段名后按序号拆
                body = line.split("：", 1)[-1]
                points.extend([p.strip("；;。 ") for p in self._CIRCLED.split(body) if p.strip("；;。 ")])
            elif line.startswith("|") and line.count("|") >= 3:
                # 表格行：原样保留，便于复现"表头丢失导致的幻觉"
                points.append("表格数据：" + line.strip("|").replace("|", " ｜ ").strip())
        return [p for p in points if len(p) >= 4][:4]

    def generate(self, query: str, hits: List[SearchHit]) -> GeneratedAnswer:
        prompt = PROMPT_TEMPLATE.format(context=self.build_context(hits), query=query)
        steps: List[str] = []
        for hit in hits:
            steps.extend(self._extract_points(hit.chunk.text))
            if len(steps) >= 5:
                break

        if steps:
            body = "\n".join("%d. %s" % (i, s) for i, s in enumerate(steps[:5], start=1))
            sources = "；".join("%s（片段 %d，相似度 %.2f）" % (h.chunk.source, h.chunk.chunk_index, h.score)
                               for h in hits)
            text = ("根据召回资料，建议按以下步骤排查：\n%s\n\n【来源】%s\n"
                    "【提示】以上内容由通用检索片段拼装，未做工业安全校验。" % (body, sources))
        else:
            # 召回片段没有可执行内容 → 输出"看起来合理但落不了地"的通用建议
            text = ("这可能是由负载过重、散热不良或部件老化造成的。建议您：\n"
                    "1. 检查设备负载情况；\n2. 检查冷却风机是否正常运转；\n"
                    "3. 停机后触摸外壳判断是否过热；\n4. 联系维修人员进一步处理。\n\n"
                    "【来源】%s（未检索到可执行操作规程）" % "；".join(h.chunk.source for h in hits))

        return GeneratedAnswer(text=text, prompt_tokens=estimate_tokens(prompt),
                               completion_tokens=estimate_tokens(text), mode=self.mode)


def build_generator() -> BaseGenerator:
    """按配置选择生成后端；API 模式缺参数时自动回落离线模板。"""
    if SETTINGS.llm_mode == "api" and SETTINGS.llm_base_url:
        try:
            return OpenAICompatGenerator()
        except Exception as exc:
            print("[generator] API 模式不可用（%s），回落离线模板" % exc)
    return OfflineTemplateGenerator()
