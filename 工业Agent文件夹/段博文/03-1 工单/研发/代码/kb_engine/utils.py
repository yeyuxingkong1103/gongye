# -*- coding: utf-8 -*-
"""通用工具：哈希、ID、JSON 读写、文本归一化与计时。"""
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Any


def sha256_bytes(data: bytes) -> str:
    """计算字节内容哈希，用于“来源哈希”追溯。"""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """计算文本哈希（UTF-8），用于 Chunk 去重与缓存键。"""
    return sha256_bytes(text.encode("utf-8"))


def short_hash(text: str, length: int = 10) -> str:
    """取哈希前若干位，生成可读的短 ID。"""
    return sha256_text(text)[:length]


def make_asset_id(rel_path: str) -> str:
    """资产 ID 规则：KB-<路径哈希前 10 位>，全库唯一且可由路径反查。"""
    return f"KB-{short_hash(rel_path)}"


def make_doc_id(rel_path: str) -> str:
    """文档 ID 规则：DOC-<路径哈希前 10 位>。"""
    return f"DOC-{short_hash(rel_path)}"


def read_json(path: Path, default: Any = None) -> Any:
    """读取 JSON，文件不存在时返回默认值。"""
    if not Path(path).exists():
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any) -> None:
    """写入 JSON（缩进 2、保留中文），自动创建父目录。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def append_jsonl(path: Path, record: dict) -> None:
    """追加一行 JSONL，用于解析错误、审计日志等流式记录。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list:
    """读取 JSONL；文件不存在时返回空列表。"""
    if not Path(path).exists():
        return []
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def normalize_text(text: str) -> str:
    """文本归一化：全角转半角、去零宽字符、压缩空白。"""
    text = unicodedata.normalize("NFKC", text or "")          # 全角字符统一为半角
    text = re.sub(r"[\u200b-\u200f\u2028\u2029\ufeff]", "", text)  # 去掉零宽与方向控制符
    text = re.sub(r"[ \t\u3000]+", " ", text)                  # 多空格压缩
    text = re.sub(r"\n{3,}", "\n\n", text)                     # 多余空行压缩
    return text.strip()


def clean_cell(cell: str) -> str:
    """清洗 Markdown 表格单元格：去掉粗体标记、行内代码与多余空白。"""
    cell = re.sub(r"\*\*(.*?)\*\*", r"\1", cell or "")
    cell = re.sub(r"`(.*?)`", r"\1", cell)
    return normalize_text(cell)


def now_ms() -> int:
    """当前毫秒时间戳。"""
    return int(time.time() * 1000)


def timer() -> "Timer":
    """返回一个简易计时器，with 语句结束后可读 elapsed。"""
    return Timer()


class Timer:
    """上下文计时器：记录单文件/单阶段耗时。"""

    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.elapsed = 0.0

    def __enter__(self) -> "Timer":
        self.start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.elapsed = time.perf_counter() - self.start

    def ms(self) -> float:
        """返回毫秒数（未结束时可实时读取）。"""
        return round((time.perf_counter() - self.start) * 1000, 2)
