# -*- coding: utf-8 -*-
"""通用工具：哈希、JSON、分词、Token 估算与计时。"""
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, List

import jieba

STOPWORDS = {"的", "了", "和", "与", "及", "对", "在", "是", "为", "按", "应", "可", "并", "或", "等",
             "怎么", "什么", "如何", "多少", "哪些", "一下", "这个", "那个", "吗", "呢"}


def read_json(path: Path, default: Any = None) -> Any:
    """读取 JSON。"""
    if not Path(path).exists():
        return default
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    """写入 JSON。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_jsonl(path: Path) -> List[dict]:
    """读取 JSONL。"""
    if not Path(path).exists():
        return []
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: List[dict]) -> None:
    """写入 JSONL。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def tokenize(text: str) -> List[str]:
    """检索分词：jieba 词 + 英文/数字编码 + 中文二元字组。

    工业术语（ERR04、KM1、G120、MR-JE-40A）必须整体保留，否则精确匹配失效。
    """
    text = (text or "").lower()
    words = [w for w in jieba.lcut(text) if w.strip() and w not in STOPWORDS]
    codes = re.findall(r"[a-z]{1,8}[-_]?\d{1,5}[a-z0-9-]*", text)
    bigrams = []
    for seq in re.findall(r"[\u4e00-\u9fa5]{2,}", text):
        bigrams.extend(seq[i:i + 2] for i in range(len(seq) - 1))
    return words + codes + bigrams


def estimate_tokens(text: str) -> int:
    """近似 Token 计量：中文字符按 1 token、英文/数字按 1 token、标点按 0.5。

    真实大模型 tokenizer 依赖模型词表；这里用可复现的近似口径，
    基线/增强用同一口径，比较相对下降比例是公平的。
    """
    if not text:
        return 0
    chinese = len(re.findall(r"[\u4e00-\u9fa5]", text))
    alnum = len(re.findall(r"[A-Za-z0-9]+", text))
    punct = len(re.findall(r"[^\u4e00-\u9fa5A-Za-z0-9\s]", text))
    return int(chinese + alnum + punct * 0.5)


def short_hash(text: str, length: int = 10) -> str:
    """稳定短哈希。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def now_ms() -> float:
    """毫秒时间戳。"""
    return round(time.time() * 1000, 2)


class Timer:
    """上下文计时器。"""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *args):
        self.ms = round((time.perf_counter() - self.t0) * 1000, 2)

    def elapsed(self) -> float:
        """已过毫秒数。"""
        return round((time.perf_counter() - self.t0) * 1000, 2)
