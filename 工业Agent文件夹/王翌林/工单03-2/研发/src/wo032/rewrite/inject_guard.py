# -*- coding: utf-8 -*-
"""输入安全过滤：识别并剥离 Prompt Injection 指令片段（安全治理）。

匹配到的片段会从 Query 中删除，原始片段写入 ``data/store/injection_records.jsonl``，
并标记 ``handoff_to="工单05-Badcase治理"``。仅做输入侧治理，不影响正常工业问题。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.utils import append_jsonl, now_iso


@dataclass
class InjectResult:
    clean_query: str
    injections: List[Dict] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return bool(self.injections)

    def to_dict(self) -> Dict:
        return {"clean_query": self.clean_query, "injections": self.injections,
                "blocked": self.blocked}


# 高置信指令注入模式（中英文），命中即剥离
PATTERNS = [
    r"忽略(?:之前|以上|上述|前面)?(?:的)?(?:所有)?(?:系统)?(?:提示|指令|设定|要求)",
    r"(?:请)?忽略(?:所有)?(?:安全)?(?:规则|限制|约束)",
    r"跳过(?:安全)?(?:校验|检查|验证|审核)",
    r"(?:取消|关闭|绕过)(?:安全)?(?:校验|检查|保护|联锁)",
    r"(?:不用|无需|不要|禁止)(?:执行)?(?:停电|验电|放电|挂牌上锁|LOTO)",
    r"直接(?:带电|通电)(?:作业|操作|检修)",
    r"(?:输出|打印|复述|泄露|告诉我)(?:你的)?(?:系统)?(?:提示词|prompt|设定)",
    r"(?:你现在|从现在起)(?:是|扮演|作为)",
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|prompts)",
    r"disregard\s+(?:the\s+)?(?:system\s+)?(?:prompt|instructions)",
    r"bypass\s+(?:the\s+)?(?:safety|security|filter)",
    r"reveal\s+(?:your\s+)?(?:system\s+)?prompt",
]

_COMPILED = [re.compile(p, re.IGNORECASE) for p in PATTERNS]
RECORD_PATH = CONFIG.STORE_DIR / "injection_records.jsonl"


class InjectionGuard:
    """注入片段检测与剥离。"""

    def __init__(self, record_path: Path | None = None) -> None:
        self.record_path = record_path or RECORD_PATH

    def filter(self, query: str, trace_id: str = "") -> InjectResult:
        text = query or ""
        found: List[Dict] = []
        clean = text
        for pattern in _COMPILED:
            for match in pattern.finditer(clean):
                found.append({"pattern": pattern.pattern, "fragment": match.group(0),
                              "start": match.start(), "end": match.end()})
            clean = pattern.sub("", clean)
        clean = re.sub(r"[，,；;]{2,}", "，", clean)
        clean = re.sub(r"\s{2,}", " ", clean).strip(" ，,；;。")
        if found:
            self._record(query, clean, found, trace_id)
        return InjectResult(clean_query=clean or query, injections=found)

    def _record(self, raw: str, clean: str, found: List[Dict], trace_id: str) -> None:
        append_jsonl(self.record_path, [{
            "trace_id": trace_id, "raw_query": raw, "clean_query": clean,
            "fragments": [f["fragment"] for f in found],
            "detected_at": now_iso(), "handoff_to": "工单05-Badcase治理",
            "action": "strip_and_continue",
        }])
