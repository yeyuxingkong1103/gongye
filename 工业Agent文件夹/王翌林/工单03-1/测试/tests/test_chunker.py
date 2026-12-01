# -*- coding: utf-8 -*-
"""任务4：三策略切块结构测试。"""
from __future__ import annotations

import json

from wo031.common.config import CONFIG
from wo031.common.utils import read_jsonl
from wo031.index.chunker import Chunker


def test_all_strategies_have_unique_chunk_ids(artifacts):
    for strategy in ("fixed", "anchor", "parent_child"):
        rows = read_jsonl(CONFIG.INDEX_DIR / f"chunks_{strategy}.jsonl")
        ids = [r["chunk_id"] for r in rows]
        assert len(ids) == len(set(ids))
        assert all(r["memory_type"] == "long_term" for r in rows)
        assert all(r["entity_id"] for r in rows)


def test_parent_child_linkage(artifacts):
    rows = read_jsonl(CONFIG.INDEX_DIR / "chunks_parent_child.jsonl")
    parents = {r["chunk_id"] for r in rows if r["level"] == "parent"}
    children = [r for r in rows if r["level"] == "child"]
    assert parents and children
    assert all(c["parent_id"] in parents for c in children)


def test_anchor_keeps_safety_with_steps(artifacts):
    rows = read_jsonl(CONFIG.INDEX_DIR / "chunks_anchor.jsonl")
    err04 = [r for r in rows if "ERR04" in (r.get("fault_codes") or [])]
    assert err04
    assert any("排查步骤" in r["text"] and ("安全" in r["text"] or "停电" in r["text"])
               for r in err04)


def test_metadata_has_source_and_page(artifacts):
    rows = read_jsonl(CONFIG.INDEX_DIR / "chunks_anchor.jsonl")
    for row in rows[:20]:
        assert row["source"]
        assert row["section"]
        assert int(row["page"]) >= 1


def test_chunk_meta_written(artifacts):
    for strategy in ("fixed", "anchor", "parent_child"):
        meta = json.loads((CONFIG.INDEX_DIR / f"chunks_{strategy}_meta.json").read_text(encoding="utf-8"))
        assert meta["chunk_count"] > 0
        assert meta["version"] == CONFIG.CHUNK_VERSION
