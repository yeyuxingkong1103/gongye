"""通用工具：JSONL、哈希、Token 近似计数、Trace 结构、计时。"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Iterable


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def short_hash(text: str, n: int = 12) -> str:
    return sha256(text)[:n]


def now_ms() -> int:
    return int(time.time() * 1000)


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def dump_jsonl(path: Path, rows: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def approx_tokens(text: str) -> int:
    """近似 Token 计数：中文按 1 字≈1.5 token，英文按词，取上界。"""
    if not text:
        return 0
    zh = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - zh
    return int(zh * 1.5 + other * 0.35) + 2


@dataclass
class Span:
    span_id: str
    trace_id: str
    name: str
    start_ms: int
    end_ms: int = 0
    status: str = "ok"
    tokens_in: int = 0
    tokens_out: int = 0
    evidence: str = ""
    error: str = ""

    @property
    def duration_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["duration_ms"] = self.duration_ms
        return d


@dataclass
class Trace:
    """OpenTelemetry GenAI 兼容的轻量 Trace 结构。"""
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    spans: list[Span] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def start(self, name: str, evidence: str = "") -> Span:
        s = Span(uuid.uuid4().hex[:16], self.trace_id, name, now_ms(), evidence=evidence)
        self.spans.append(s)
        return s

    @staticmethod
    def finish(span: Span, **kw) -> Span:
        span.end_ms = now_ms()
        for k, v in kw.items():
            if hasattr(span, k):
                setattr(span, k, v)
        return span

    @property
    def total_ms(self) -> int:
        if not self.spans:
            return 0
        return max(s.end_ms for s in self.spans if s.end_ms) - min(s.start_ms for s in self.spans)

    @property
    def total_tokens(self) -> int:
        return sum(s.tokens_in + s.tokens_out for s in self.spans)

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "total_ms": self.total_ms,
            "total_tokens": self.total_tokens,
            "meta": self.meta,
            "spans": [s.to_dict() for s in self.spans],
        }
