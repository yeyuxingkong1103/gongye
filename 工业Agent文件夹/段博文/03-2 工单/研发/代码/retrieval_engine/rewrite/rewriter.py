# -*- coding: utf-8 -*-
"""Query 改写：黑话扩展 + 实体抽取 + 可选 LLM 并行支路（200ms 超时）。

为什么默认走规则：
- 工业黑话是有限集合，可枚举、可回归测试，准确率比通用大模型更稳定；
- 规则耗时 <2ms，满足“用户可感知延迟 <250ms”的要求；
- 配好 DASHSCOPE_API_KEY 后，LLM 支路与规则支路并行，谁先返回用谁，
  LLM 超时则自动回退规则，不会拖慢主链路。
"""
import asyncio
import re
import time

from .. import config
from ..models import RewriteResult
from ..utils import short_hash
from .injection import InjectionFilter
from .jargon import ALIAS_INDEX

CODE_RE = re.compile(r"\b(ERR\d{2,3}|F\d{4,5}|OB\d{1,3}|A\.\d{3}|[A-Z]{2,3}\d{1,3})\b")
COMPONENT_RE = re.compile(r"\b(QF|KM|FR|KA|FU|SB|HL|U|M|PLC)\d{1,3}\b")
MODEL_RE = re.compile(
    r"\b(S7-\d{3}[A-Z0-9-]*|G120[A-Z0-9\s-]*|MR-JE-\d+A|HG-KN\d+[A-Z]?J|E2E-X\d+[A-Z0-9]+|"
    r"E6B2[-A-Z0-9]*|AVM58N[-A-Z0-9]*|MPM480|GL-06|XB008|6ES7[\sA-Z0-9-]+)\b",
    re.IGNORECASE,
)
# 设备/资产编码：EJ2-A01-M-003 这类“区域-产线-类型-序号”，至少两段连字符
DEVICE_RE = re.compile(r"\b[A-Z]{2,4}\d?-[A-Z0-9]{1,6}(?:-[A-Z0-9]{1,6})+\b", re.IGNORECASE)


class QueryRewriter:
    """把口语 Query 改写为“原话 + 标准术语 + 实体码”。"""

    def __init__(self) -> None:
        self.filter = InjectionFilter()
        self._cache = {}

    async def rewrite(self, query: str) -> RewriteResult:
        """异步改写入口：规则与 LLM 并行，250ms 内返回。"""
        cache_key = short_hash(query)
        if cache_key in self._cache:
            return self._cache[cache_key]
        start = time.perf_counter()
        safe = self.filter.sanitize(query)
        rule_result = self._rules(safe["query"])
        tasks = [asyncio.create_task(self._llm(safe["query"]))]
        done, pending = await asyncio.wait(tasks, timeout=config.LLM_TIMEOUT)
        for task in pending:
            task.cancel()
        llm_text = ""
        for task in done:
            try:
                llm_text = task.result() or ""
            except Exception:  # noqa: BLE001 - LLM 失败静默回退
                llm_text = ""
        # 关键：必须保留用户原话，标准词只做“追加”，否则没有黑话的查询会变成空串，
        # 导致向量化得到零向量、召回全空。这也是“改写而非替换”的设计原则。
        if llm_text:
            merged = " ".join(part for part in (safe["query"], rule_result, llm_text) if part)
            source = "rules+llm"
        else:
            merged = " ".join(part for part in (safe["query"], rule_result) if part)
            source = "rules"
        result = RewriteResult(
            normalized_query=merged.strip(),
            entities=self._entities(safe["query"]),
            jargon_hits=sorted({canonical for alias, canonical in ALIAS_INDEX
                                if alias.lower() in safe["query"].lower()}),
            source=source,
            blocked=safe["blocked"],
            note="、".join(safe["hits"]),
        )
        # 计算结果耗时并写入结果（供 API 返回）
        result.rewrite_ms = round((time.perf_counter() - start) * 1000, 2)
        self._cache[cache_key] = result
        return result

    @staticmethod
    def _rules(query: str) -> str:
        """最长别名优先替换，追加标准词但保留原话。"""
        additions = []
        for alias, canonical in ALIAS_INDEX:
            if alias.lower() in query.lower():
                additions.append(canonical)
        return " ".join(dict.fromkeys(additions))

    @staticmethod
    def _entities(query: str) -> list:
        """抽取故障码、元件编号、设备型号，供精排与图谱使用。"""
        entities = []
        for regex in (CODE_RE, COMPONENT_RE, MODEL_RE, DEVICE_RE):
            entities.extend(m.group(0).strip() for m in regex.finditer(query))
        return sorted(set(e.upper() for e in entities))

    async def _llm(self, query: str) -> str:
        """可选 LLM 支路：未配置 Key 时直接返回空。"""
        if not config.LLM_API_KEY:
            return ""
        try:
            from openai import AsyncOpenAI  # type: ignore
            client = AsyncOpenAI(api_key=config.LLM_API_KEY,
                                 base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
            resp = await asyncio.wait_for(client.chat.completions.create(
                model="qwen-turbo",
                messages=[{"role": "system", "content": "把工业现场黑话改写为标准术语，只输出术语。"},
                          {"role": "user", "content": query}],
                max_tokens=40, temperature=0,
            ), timeout=config.LLM_TIMEOUT)
            return (resp.choices[0].message.content or "").strip()
        except Exception:  # noqa: BLE001
            return ""
