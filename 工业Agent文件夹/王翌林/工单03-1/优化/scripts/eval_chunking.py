#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""单独执行切块 Hit@3 对照评测。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo031.index.evaluator import run_comparison  # noqa: E402


def main() -> None:
    result = run_comparison()
    print(f"Embedding: {result['embedder']['name']} ({result['embedder']['dim']} dim)")
    print(f"{'策略':<14}{'Hit@3':>8}{'MRR':>8}{'P50(ms)':>10}{'P95(ms)':>10}")
    for strategy, row in result["results"].items():
        print(f"{strategy:<14}{row['hit3']:>7.2%}{row['mrr']:>8.3f}"
              f"{row['p50_ms']:>10.1f}{row['p95_ms']:>10.1f}")
    print(json.dumps(result["delta_vs_fixed"], ensure_ascii=False))


if __name__ == "__main__":
    main()
