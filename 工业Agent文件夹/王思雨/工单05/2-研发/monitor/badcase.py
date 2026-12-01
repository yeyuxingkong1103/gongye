"""Badcase 治理（工单02/05）：badcase 池 ≥20 条 → 人工标注 → 回收修复 → 回归。

池子来源：评测产生的 badcases_baseline.jsonl / badcases_hybrid.jsonl，去重后精选
覆盖 exact_code / multi_param / high_risk 三类的代表性 badcase 入池。
标注后回收：修复检索/提示词，再跑回归评测确认 badcase 收敛。
"""
from __future__ import annotations

import json
from pathlib import Path

from industrial_diag.config import settings
from industrial_diag.utils.hashing import sha256_hex
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

POOL_PATH = settings.kb_dir / "badcases_pool.jsonl"
MIN_POOL = 20


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_pool() -> list[dict]:
    return _read_jsonl(POOL_PATH)


def build_pool(min_count: int = MIN_POOL) -> list[dict]:
    """从 baseline + hybrid badcase 中精选代表性入池（覆盖三类别，去重）。"""
    sources = [
        settings.kb_dir / "badcases_baseline.jsonl",
        settings.kb_dir / "badcases_hybrid.jsonl",
        settings.kb_dir / "badcases_dense_fixed.jsonl",
        settings.kb_dir / "badcases_dense_parent_child.jsonl",
    ]
    seen: set[str] = set()
    pool: list[dict] = []
    by_cat: dict[str, list[dict]] = {}
    for src in sources:
        for b in _read_jsonl(src):
            q = b.get("query", "")
            key = sha256_hex(q)[:16]
            if key in seen:
                continue
            seen.add(key)
            cat = b.get("category", "unknown")
            entry = {
                "badcase_id": f"BC-{len(pool)+1:04d}",
                "query": q,
                "category": cat,
                "expected_doc": b.get("expected_doc"),
                "expected_section": b.get("expected_section"),
                "top3": b.get("top3"),
                "root_cause_category": _classify(b),
                "annotation": None,        # 人工标注待填
                "status": "open",          # open / fixed / wontfix
                "source": b.get("config", "eval"),
            }
            by_cat.setdefault(cat, []).append(entry)
            pool.append(entry)
    # 保证三类别均衡覆盖：每类至少取若干，再补足到 min_count
    selected: list[dict] = []
    per_cat = max(3, min_count // 3 + 1)
    for items in by_cat.values():
        selected.extend(items[:per_cat])
    # 去重（同 query 可能跨类别）
    dedup = []
    seen2 = set()
    for e in selected:
        k = e["query"]
        if k not in seen2:
            seen2.add(k)
            dedup.append(e)
    # 不足则用其余补齐
    for e in pool:
        if len(dedup) >= min_count:
            break
        if e["query"] not in seen2:
            seen2.add(e["query"])
            dedup.append(e)
    # 重新编号
    for i, e in enumerate(dedup, 1):
        e["badcase_id"] = f"BC-{i:04d}"
    _write_jsonl(POOL_PATH, dedup)
    logger.info("badcase 池构建: %d 条（目标 ≥%d）", len(dedup), min_count)
    return dedup


def _classify(b: dict) -> str:
    """badcase 根因分类：召回/排序/分块/匹配。"""
    top3 = b.get("top3") or []
    exp_doc = b.get("expected_doc") or ""
    docs = {t.get("src") for t in top3 if isinstance(t, dict)}
    if exp_doc and exp_doc not in docs:
        return "recall"          # 证据根本没召回
    if exp_doc in docs:
        return "ranking"         # 召回了但排序没进 top3（或匹配失败）
    return "unknown"


def annotate(badcase_id: str, label: str, note: str = "") -> bool:
    """人工标注：label 为根因分类修正或处置结论。"""
    pool = load_pool()
    for e in pool:
        if e["badcase_id"] == badcase_id:
            e["annotation"] = {"label": label, "note": note}
            _write_jsonl(POOL_PATH, pool)
            return True
    return False


def mark_fixed(badcase_id: str) -> bool:
    pool = load_pool()
    for e in pool:
        if e["badcase_id"] == badcase_id:
            e["status"] = "fixed"
            _write_jsonl(POOL_PATH, pool)
            return True
    return False


def pool_stats() -> dict:
    pool = load_pool()
    by_cat: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for e in pool:
        by_cat[e["category"]] = by_cat.get(e["category"], 0) + 1
        by_status[e["status"]] = by_status.get(e["status"], 0) + 1
    return {"total": len(pool), "by_category": by_cat, "by_status": by_status,
            "meets_min": len(pool) >= MIN_POOL}
