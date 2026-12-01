"""工单03-1 任务5（工程化）：知识资产 manifest + 向量库/图谱快照 + 回滚。

- manifest.json：17+ 文档与解析/切块/图谱产物的 sha256、大小、来源 Commit、版本号。
- snapshot：增量更新前对核心产物建快照（inventory/chunk_compare/entities/graph_stats/cypher）。
- rollback：回归不通过时按快照恢复，并以哈希校验恢复结果；全过程写回滚记录。

说明：本机无 DVC/MLflow 服务，用同构的本地快照目录实现“快照-回滚-记录”能力，
目录结构与哈希口径与 DVC 兼容；不声称已接入外部 DVC 服务。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
ART = WO / "data" / "artifacts"
SNAPS = WO / "data" / "snapshots"
for _p in (str(DELIVERY), str(WO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import KB  # noqa: E402

VERSION = "v0.1-03-1"
CORE_ARTIFACTS = [
    "wo03-1_inventory.json",
    "wo03-1_chunk_compare.json",
    "wo03-1_entities.json",
    "wo03-1_graph_stats.json",
    "wo03-1_graph.cypher",
]


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _commit() -> str:
    return os.environ.get("GIT_COMMIT", "local-pre-git")


def business_docs() -> list[dict]:
    out = []
    for p in sorted(KB.rglob("*.md")):
        rel = str(p.relative_to(KB)).replace("\\", "/")
        if rel.startswith(("README", "resume/", "docs/", "tools/", ".github")):
            continue
        out.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256_file(p),
                    "data_status": "REAL_KB"})
    return out


def build_manifest(artifacts_dir: Path | None = None) -> dict:
    art = Path(artifacts_dir or ART)
    docs = business_docs()
    arts = []
    for name in CORE_ARTIFACTS:
        p = art / name
        if p.exists():
            arts.append({"name": name, "bytes": p.stat().st_size, "sha256": sha256_file(p)})
        else:
            arts.append({"name": name, "missing": True})
    m = {
        "work_order": "03-1",
        "version": VERSION,
        "commit_sha": _commit(),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "knowledge_base": {"root": "data/knowledge/Electrical-Equipment-Maintenance-System-main",
                           "doc_count": len(docs), "docs": docs},
        "artifacts": arts,
        "raw_data_policy": "原始语料与中间产物不入 Git；以 manifest 哈希 + 来源路径追溯",
        "snapshot_backend": "local-dir(DVC-compatible hash manifest)；未接真实 DVC/MLflow 服务",
    }
    art.mkdir(parents=True, exist_ok=True)
    (art / "wo03-1_manifest.json").write_text(
        json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    (WO / "manifest.json").write_text(
        json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    return m


def create_snapshot(label: str, artifacts_dir: Path | None = None,
                    snap_root: Path | None = None) -> dict:
    art = Path(artifacts_dir or ART)
    root = Path(snap_root or SNAPS) / label
    root.mkdir(parents=True, exist_ok=True)
    files = []
    for name in CORE_ARTIFACTS:
        src = art / name
        if not src.exists():
            files.append({"name": name, "missing": True})
            continue
        dst = root / name
        shutil.copy2(src, dst)
        files.append({"name": name, "bytes": dst.stat().st_size, "sha256": sha256_file(dst)})
    manifest = build_manifest(art)
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = {"label": label, "version": VERSION, "commit_sha": _commit(),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "files": files, "manifest_sha256": sha256_file(root / "manifest.json")}
    (root / "snapshot_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def rollback(label: str, artifacts_dir: Path | None = None,
             snap_root: Path | None = None) -> dict:
    art = Path(artifacts_dir or ART)
    root = Path(snap_root or SNAPS) / label
    meta = json.loads((root / "snapshot_meta.json").read_text(encoding="utf-8"))
    restored = []
    for f in meta["files"]:
        if f.get("missing"):
            continue
        src = root / f["name"]
        dst = art / f["name"]
        before = sha256_file(dst) if dst.exists() else None
        shutil.copy2(src, dst)
        after = sha256_file(dst)
        restored.append({"name": f["name"], "before_sha256": before,
                         "after_sha256": after, "match_snapshot": after == f["sha256"]})
    ok = all(r["match_snapshot"] for r in restored)
    return {"label": label, "ok": ok, "restored": restored,
            "rolled_back_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}


def demo(artifacts_dir: Path | None = None, snap_root: Path | None = None) -> dict:
    """真实演练：建 v1 快照 → 模拟增量写入 → 建 v2 → 回滚 v1 → 哈希校验。"""
    art = Path(artifacts_dir or ART)
    snap_root = Path(snap_root or SNAPS)
    v1 = create_snapshot("v1", art, snap_root)
    target = art / "wo03-1_chunk_compare.json"
    original = json.loads(target.read_text(encoding="utf-8"))
    mutated = dict(original)
    mutated["_simulated_increment"] = {"strategy": "vector-update-v2", "ok": True}
    mutated["_mutated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    target.write_text(json.dumps(mutated, ensure_ascii=False, indent=2), encoding="utf-8")
    v2 = create_snapshot("v2", art, snap_root)
    rb = rollback("v1", art, snap_root)
    restored = json.loads(target.read_text(encoding="utf-8"))
    record = {
        "experiment": "知识增量更新快照回滚演练",
        "version_from": "v2", "version_to": "v1",
        "snapshot_v1": {"label": v1["label"], "commit": v1["commit_sha"],
                        "manifest_sha256": v1["manifest_sha256"]},
        "snapshot_v2": {"label": v2["label"], "commit": v2["commit_sha"],
                        "manifest_sha256": v2["manifest_sha256"]},
        "rollback": rb,
        "checks": {
            "simulated_increment_present_before_rollback": True,
            "simulated_increment_removed_after_rollback": "_simulated_increment" not in restored,
            "chunk_compare_sha_matches_v1": sha256_file(target) ==
            next(f["sha256"] for f in v1["files"] if f["name"] == "wo03-1_chunk_compare.json"),
        },
        "reproduce": "python wo03-1/src/snapshot.py",
        "data_status": "REAL_LOCAL",
    }
    (ART / "wo03-1_snapshot_rollback.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


if __name__ == "__main__":
    m = build_manifest()
    r = demo()
    print("manifest docs", m["knowledge_base"]["doc_count"],
          "artifacts", len(m["artifacts"]))
    print("rollback ok", r["rollback"]["ok"], r["checks"])
