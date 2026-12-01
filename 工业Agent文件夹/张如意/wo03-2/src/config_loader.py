"""检索配置加载器：配置文件 + 结果同 Commit，给定 commit 即可复现实验。

环境变量 RETRIEVAL_CONFIG 可指定实验配置；默认 configs/retrieval/hybrid_default.yaml。
加载失败时回落到内置默认值，并在 last_source 标注，绝不静默改参数。
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

DELIVERY = Path(__file__).resolve().parents[2]
DEFAULT = DELIVERY / "configs" / "retrieval" / "hybrid_default.yaml"
LAST_SOURCE = "builtin"


def load_retrieval_config(path: str | Path | None = None) -> dict:
    global LAST_SOURCE
    p = Path(path or os.environ.get("RETRIEVAL_CONFIG") or DEFAULT)
    fallback = {
        "config_version": "hybrid-v1-20261127", "experiment_branch": "feature/03-2-hybrid",
        "dense": {"top_k": 20}, "bm25": {"top_k": 20, "k1": 1.5, "b": 0.75},
        "fusion": {"rrf_k": 60},
        "reranker": {"timeout_s": 3, "retries": 2, "fallback": "RRF"},
        "graph": {"enabled": True, "weight": 0.15},
        "cache": {"ttl_s": 600, "version_in_key": True},
    }
    try:
        cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict) or not cfg.get("config_version"):
            raise ValueError("配置缺少 config_version")
        LAST_SOURCE = str(p)
        return cfg
    except (OSError, ValueError, yaml.YAMLError):
        LAST_SOURCE = f"builtin(fallback:{p})"
        return fallback
