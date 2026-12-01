# -*- coding: utf-8 -*-
"""通用工具：哈希、原子 JSON 读写、计时器、Git 版本号。"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, Optional


def sha256_file(path: Path, block_size: int = 65536) -> str:
    """计算文件 SHA-256，用于资产来源哈希与去重。"""
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


def short_hash(text: str, length: int = 10) -> str:
    """文本短哈希（资产 ID / 实体 ID）。"""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:length].upper()


def now_iso() -> str:
    """统一时间戳格式，便于日志与解析产物对照。"""
    return datetime.now().isoformat(timespec="seconds")


def json_read(path: Path, default: Any = None) -> Any:
    """容错读取 JSON：文件缺失/损坏时返回默认值，避免链路中断。"""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def json_write(path: Path, data: Any) -> None:
    """原子写入 JSON：先写临时文件再替换，避免并发半截文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def append_jsonl(path: Path, rows: list) -> None:
    """追加 JSONL，用于解析日志、异常台账等只增不改的证据文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list:
    """读取 JSONL，自动忽略空行。"""
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def safe_name(text: str) -> str:
    """把路径/编号转换为可安全落盘的文件名。"""
    return re.sub(r"[^\w\u4e00-\u9fa5.-]+", "_", text.replace("/", "_").replace("\\", "_"))


@contextmanager
def timer() -> Iterator[Dict[str, float]]:
    """计时上下文：with timer() as t: ... 结束后 t["elapsed_ms"] 可用。"""
    box: Dict[str, float] = {}
    start = time.perf_counter()
    try:
        yield box
    finally:
        box["elapsed_ms"] = round((time.perf_counter() - start) * 1000, 2)


def git_sha(cwd: Optional[Path] = None) -> str:
    """读取当前 Commit SHA；无 Git 仓库时返回 WORKTREE（便于溯源与对照）。"""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd or Path(__file__).resolve().parents[4]),
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except Exception:
        return "WORKTREE"
