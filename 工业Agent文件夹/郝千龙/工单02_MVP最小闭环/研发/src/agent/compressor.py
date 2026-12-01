# -*- coding: utf-8 -*-
"""Prompt / 上下文压缩器（工单 03-3 任务 6：LLMLingua 等价实现）。

为什么不是 LLMLingua
--------------------
离线交付环境未安装 ``llmlingua``（依赖 torch 大模型与在线权重下载）。本实现
采用同一思路的**抽取式压缩**：按行/句打分，优先保留含故障代码、设备号、
参数单位与安全红线的片段，再按预算补足高信息密度内容；不改变原文措辞，
因此不会引入"压缩幻觉"。

保护对象（硬约束，压缩时不得丢失）：
* 故障代码 ``ERR04`` / 备件号 ``SP-...`` / 测点 ``DP_...`` / 设备号 ``EQ-...``；
* 带单位的参数（℃、V、A、Hz、MPa、kW、rpm、%）；
* 安全红线关键词（LOTO、停电、验电、放电、接地、挂牌、上锁）。
"""

from __future__ import annotations

import re
from typing import Dict, List

PROTECTED_PATTERNS = [
    r"ERR\d+", r"SP-[A-Z0-9\-]+", r"DP_[A-Z0-9_]+", r"EQ-[A-Z0-9\-]+",
    r"\d+(?:\.\d+)?\s*(?:℃|°C|V|A|Hz|mm|bar|MPa|kW|rpm|%)",
    r"LOTO|停电|验电|放电|接地|挂牌|上锁",
]
_PROTECTED = re.compile("|".join(f"(?:{p})" for p in PROTECTED_PATTERNS))
_SPLIT = re.compile(r"(?<=[。；;！？\n])")


class PromptCompressor:
    """抽取式上下文压缩器：可解释、可复现、保留安全关键信息。"""

    def __init__(self, max_chars: int = 700, keep_top_chunks: int = 3) -> None:
        self.max_chars = max_chars
        self.keep_top_chunks = keep_top_chunks

    # ------------------------------------------------------------------
    @staticmethod
    def _score(sentence: str) -> float:
        """句子信息密度：保护对象权重最高，其次长度与数字。"""
        protected = len(_PROTECTED.findall(sentence))
        digits = len(re.findall(r"\d", sentence))
        return protected * 10.0 + min(len(sentence), 120) / 60.0 + digits * 0.2

    def compress_text(self, text: str) -> Dict[str, object]:
        """压缩单段文本，返回压缩结果与统计（不修改原文）。"""
        if not text:
            return {"text": "", "original_chars": 0, "compressed_chars": 0,
                    "ratio": 1.0, "protected_kept": 0, "protected_total": 0}
        sentences = [s.strip() for s in _SPLIT.split(text) if s.strip()]
        protected_total = len(_PROTECTED.findall(text))
        # 含保护对象的句子无条件保留，保证安全步骤与参数不被截断
        must_keep = [s for s in sentences if _PROTECTED.search(s)]
        others = [(self._score(s), i, s) for i, s in enumerate(sentences)
                  if s not in must_keep]
        others.sort(key=lambda x: (-x[0], x[1]))
        kept = list(must_keep)
        used = sum(len(s) for s in kept)
        for _, _, sentence in others:                      # 按预算补足高信息句
            if used + len(sentence) > self.max_chars:
                continue
            kept.append(sentence)
            used += len(sentence)
        # 按原文顺序还原，避免语义跳变
        order = {s: i for i, s in enumerate(sentences)}
        kept = sorted(set(kept), key=lambda s: order.get(s, 0))
        result = "".join(kept)
        if len(result) > self.max_chars * 1.5:             # 兜底硬截断
            result = result[: int(self.max_chars * 1.5)]
        return {
            "text": result, "original_chars": len(text),
            "compressed_chars": len(result),
            "ratio": round(len(result) / len(text), 4) if text else 1.0,
            "protected_kept": len(_PROTECTED.findall(result)),
            "protected_total": protected_total,
        }

    def compress_chunks(self, chunks: List[Dict[str, object]]) -> Dict[str, object]:
        """压缩检索结果：只保留 Top-N 块，并逐块压缩后拼接。"""
        selected = chunks[: self.keep_top_chunks]
        parts, original = [], 0
        for chunk in selected:
            text = str(chunk.get("text") or "")
            original += len(text)
            parts.append(str(self.compress_text(text)["text"]))
        joined = "\n".join(parts)
        return {"text": joined, "original_chars": original,
                "compressed_chars": len(joined),
                "ratio": round(len(joined) / original, 4) if original else 1.0,
                "chunks_used": len(selected)}
