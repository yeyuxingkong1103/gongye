"""工单03-1 工程化补强：manifest 可溯源 + 快照回滚真实演练。"""
import json
import sys
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

import snapshot  # noqa: E402


def test_manifest_covers_17_docs_and_core_artifacts():
    m = snapshot.build_manifest()
    assert m["work_order"] == "03-1"
    assert m["version"] == "v0.1-03-1"
    assert m["commit_sha"]
    assert m["knowledge_base"]["doc_count"] == 17
    for d in m["knowledge_base"]["docs"]:
        assert len(d["sha256"]) == 64 and d["bytes"] > 0
        assert d["data_status"] == "REAL_KB"
    names = {a["name"] for a in m["artifacts"]}
    assert set(snapshot.CORE_ARTIFACTS) <= names
    assert not any(a.get("missing") for a in m["artifacts"])
    assert (WO / "manifest.json").exists()
    assert (WO / "data" / "artifacts" / "wo03-1_manifest.json").exists()


def test_snapshot_rollback_removes_increment_and_hash_matches():
    record = snapshot.demo()
    assert record["rollback"]["ok"] is True
    assert record["checks"]["simulated_increment_present_before_rollback"] is True
    assert record["checks"]["simulated_increment_removed_after_rollback"] is True
    assert record["checks"]["chunk_compare_sha_matches_v1"] is True
    # 当前产物必须干净（演练后已恢复）
    current = json.loads((WO / "data" / "artifacts" / "wo03-1_chunk_compare.json")
                         .read_text(encoding="utf-8"))
    assert "_simulated_increment" not in current
    assert record["snapshot_v1"]["label"] == "v1"
    assert record["snapshot_v2"]["label"] == "v2"
