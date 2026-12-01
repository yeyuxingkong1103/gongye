# -*- coding: utf-8 -*-
"""任务1：资产盘点 / 溯源 / 异常治理测试。"""
from __future__ import annotations

import json

from wo031.common.config import CONFIG
from wo031.common.utils import read_jsonl
from wo031.ingest.inventory import AssetInventory


def test_manifest_covers_eight_categories(artifacts):
    manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
    assert manifest["doc_count"] >= 17
    assert manifest["category_count"] == 8
    assert manifest["parseable_count"] >= 17
    assert set(manifest["category_counts"]) == {
        "制度文件", "故障库", "应急演练", "台账与票样",
        "点检标准", "备件管理", "保养计划", "培训材料",
    }


def test_every_asset_has_id_hash_and_commit(artifacts):
    manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
    for asset in manifest["assets"]:
        assert asset["doc_id"].startswith("DOC-")
        assert len(asset["sha256"]) == 64
        assert asset["commit_sha"]
        assert asset["path"]


def test_trace_by_doc_id(artifacts):
    manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
    target = next(a for a in manifest["assets"] if a["path"].endswith("50个故障案例库.md"))
    row = AssetInventory().trace(target["doc_id"])
    assert row["doc_id"] == target["doc_id"]
    assert row["sha256"] == target["sha256"]
    assert row["commit_sha"] == target["commit_sha"]


def test_unsupported_file_is_not_silently_skipped(artifacts):
    errors = read_jsonl(CONFIG.STORE_DIR / "parse_errors.jsonl")
    assert any(e["error_type"] == "UNSUPPORTED_FORMAT" and e["file"].endswith(".dwg")
               for e in errors)
    assert all({"file", "error_type", "retries", "ts"} <= set(e) for e in errors)
