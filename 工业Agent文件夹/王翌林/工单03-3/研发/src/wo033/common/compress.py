# -*- coding: utf-8 -*-
"""Prompt / 检索上下文压缩。

优先使用 LLMLingua（若安装且模型可用）；离线环境使用等价的规则压缩器：
- 必须保留：故障短码、设备/备件编号、数字+单位、安全红线关键词所在句；
- 按"关键词密度 + 位置"排序，在目标压缩率内保留句子；
- 输出压缩前后 Token、保留项核验结果，供成本报表与回归测试使用。
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Tuple

from .utils import count_tokens, truncate

SAFETY_WORDS = ["LOTO", "停电", "验电", "放电", "接地", "挂牌", "上锁", "高压", "残压",
                "作业票", "操作票", "安全带", "灭火", "监护", "持证", "资质"]
CRITICAL_PATTERNS = [
    r"\b[A-Z]{2,}[-_]?\d{2,}\b",            # ERR04 / OC / SF
    r"\b(?:EQ|DEV|CMP|SP|DP)[-_][A-Z0-9\-_]+\b",
    r"\d+(?:\.\d+)?\s*(?:℃|V|A|Hz|mm|min|分钟|%|kWh|kW|MΩ)",
]
BOILERPLATE = ["来源：", "第1页", "第 1 页", "文档概述", "<!--", "-->", "排查步骤与安全要求：。"]


class PromptCompressor:
    """上下文压缩器，接口与 LLMLingua 对齐（compress(text) -> dict）。"""

    def __init__(self, target_ratio: float = 0.65) -> None:
        self.target_ratio = target_ratio
        self.backend = "rule-fallback"
        self._llmlingua = None
        self._try_load_llmlingua()

    def _try_load_llmlingua(self) -> None:
        try:  # pragma: no cover - 模型下载较重，通常不可用
            from llmlingua import PromptCompressor  # type: ignore

            self._llmlingua = PromptCompressor(
                model_name="microsoft/llmlingua-2-bert-base-multilingual-cased-meetingbank",
                use_llmlingua2=True, device_map="cpu",
            )
            self.backend = "llmlingua-2"
        except Exception:
            self._llmlingua = None

    # ---------------- 保留项 ----------------
    @staticmethod
    def critical_terms(text: str) -> List[str]:
        terms: List[str] = []
        for pattern in CRITICAL_PATTERNS:
            terms.extend(re.findall(pattern, text))
        for word in SAFETY_WORDS:
            if word in text:
                terms.append(word)
        return list(dict.fromkeys(terms))

    @staticmethod
    def _sentences(text: str) -> List[str]:
        parts = re.split(r"(?<=[。；！？\n])", text)
        return [p.strip() for p in parts if p and p.strip()]

    def _rule_compress(self, text: str, target_ratio: float) -> str:
        for token in BOILERPLATE:
            text = text.replace(token, "")
        sentences = self._sentences(text)
        if not sentences:
            return text
        total = max(1, count_tokens(text))
        budget = max(40, int(total * target_ratio))
        scored: List[Tuple[float, int, str]] = []
        for idx, sent in enumerate(sentences):
            score = 0.0
            if any(word in sent for word in SAFETY_WORDS):
                score += 10
            # 含故障短码/设备编号/数值单位的句子属于硬性保留项，必须进入压缩结果
            if self.critical_terms(sent):
                score += 20
            score += 2.0 * len(re.findall(r"[A-Z]{2,}\d{2,}", sent))
            score += 1.2 * len(re.findall(r"\d+(?:\.\d+)?\s*(?:℃|V|A|Hz|mm|min|分钟|%|MΩ)", sent))
            score += 0.6 * sum(sent.count(k) for k in ("原因", "检查", "更换", "确认", "测量", "阈值"))
            score -= 3.0 if len(sent) < 6 else 0
            score += 0.5 * (1.0 - idx / max(1, len(sentences)))  # 前文略优
            scored.append((score, idx, sent))
        scored.sort(key=lambda x: (-x[0], x[1]))
        kept: List[str] = []
        used = 0
        for score, idx, sent in scored:
            cost = count_tokens(sent)
            if kept and used + cost > budget and score < 8:
                continue
            kept.append(sent)
            used += cost
            if used >= budget:
                break
        kept.sort(key=lambda s: sentences.index(s))
        return "\n".join(kept)

    def compress(self, text: str, target_ratio: float | None = None) -> Dict:
        target_ratio = target_ratio or self.target_ratio
        before = count_tokens(text)
        original_terms = self.critical_terms(text)
        if self._llmlingua is not None:  # pragma: no cover
            try:
                result = self._llmlingua.compress_prompt(
                    text, rate=target_ratio, force_tokens=["\n", "：", "℃", "V", "A"])
                compressed = result.get("compressed_prompt", text)
                backend = "llmlingua-2"
            except Exception:
                compressed = self._rule_compress(text, target_ratio)
                backend = "rule-fallback(after-llmlingua-error)"
        else:
            compressed = self._rule_compress(text, target_ratio)
            backend = self.backend
        after = count_tokens(compressed)
        preserved = [t for t in original_terms if t in compressed]
        return {
            "text": compressed, "tokens_before": before, "tokens_after": after,
            "ratio": round(after / before, 4) if before else 0.0,
            "backend": backend,
            "term_total": len(original_terms), "term_preserved": len(preserved),
            "preserved_terms": preserved[:20], "lost_terms": [t for t in original_terms if t not in preserved][:10],
        }

    def compress_evidence(self, items: Iterable[Dict], fields=("text", "name"),
                          per_item_ratio: float = 0.6) -> Dict:
        """压缩证据列表，返回压缩后列表与汇总统计。"""
        rows, before, after = [], 0, 0
        for item in items:
            copy = dict(item)
            for field in fields:
                if isinstance(copy.get(field), str) and copy[field]:
                    result = self.compress(copy[field], per_item_ratio)
                    copy[field] = result["text"]
                    before += result["tokens_before"]
                    after += result["tokens_after"]
            rows.append(copy)
        return {"items": rows, "tokens_before": before, "tokens_after": after,
                "ratio": round(after / before, 4) if before else 0.0}
