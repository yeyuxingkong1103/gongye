# -*- coding: utf-8 -*-
"""配置加载 + 统一的 JSON/文本落盘（与工单04 相同口径：UTF-8、缩进 2、末尾换行）。

设计原则
--------
1. `configs/*.json` 是唯一事实来源：阈值、缺陷分类、门禁规则、告警规则都在配置里，
   代码不写死数字（改阈值不需要改代码，便于答辩时现场调参演示）。
2. 读取带 mtime 缓存，`reload()` 供评测中途改配置。
3. 落盘函数集中在此，保证全部产物可 diff、可审计。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from functools import lru_cache

from . import env


class ConfigError(RuntimeError):
    """配置缺失或不合规。"""


@lru_cache(maxsize=None)
def _cached(path: str, mtime: float) -> dict:
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load(name: str) -> dict:
    path = os.path.join(env.CONFIG_DIR, name)
    if not os.path.exists(path):
        raise ConfigError("缺少配置文件：%s" % path)
    return _cached(path, os.path.getmtime(path))


def reload() -> None:
    _cached.cache_clear()


# -- 常用配置快捷入口 -------------------------------------------------------
def monitoring() -> dict:
    return load("monitoring.json")


def badcase_rules() -> dict:
    return load("badcase_rules.json")


def evaluation() -> dict:
    return load("evaluation.json")


def gate() -> dict:
    return load("gate.json")


# -- 落盘 -------------------------------------------------------------------
def write_json(path: str, obj) -> None:
    env.ensure_dirs(os.path.dirname(path))
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def read_json(path: str, default=None):
    if not os.path.exists(path):
        return default
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def write_jsonl(path: str, rows) -> int:
    env.ensure_dirs(os.path.dirname(path))
    n = 0
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    return n


def read_jsonl(path: str) -> list:
    if not os.path.exists(path):
        return []
    with io.open(path, encoding="utf-8") as fh:
        return [json.loads(ln) for ln in fh if ln.strip()]


def write_text(path: str, text: str) -> None:
    env.ensure_dirs(os.path.dirname(path))
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with io.open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
