"""Snapshot and safe isolated restore; never overwrites live runtime state."""

import argparse
import hashlib
import json
import shutil
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    staging = ROOT / "work" / "backup-staging" / stamp
    staging.mkdir(parents=True)
    entries = []
    for directory in ("data/runtime", "data/derived", "configs", "contracts"):
        for source in (ROOT / directory).rglob("*"):
            if not source.is_file() or source.name.endswith(("-wal", "-shm", ".tmp")):
                continue
            relative = source.relative_to(ROOT)
            dest = staging / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source.suffix == ".sqlite":
                with sqlite3.connect(source) as src, sqlite3.connect(dest) as target:
                    src.backup(target)
            else:
                shutil.copy2(source, dest)
            entries.append(
                {"path": relative.as_posix(), "sha256": digest(dest), "bytes": dest.stat().st_size}
            )
    (staging / "snapshot-manifest.json").write_text(
        json.dumps(
            {
                "created_at": stamp,
                "note": "含本地演示凭证，仅限受控D盘；请在服务停止后备份以获得跨文件一致性。",
                "entries": entries,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    out = ROOT / "reports" / "backups" / f"snapshot-{stamp}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for source in staging.rglob("*"):
            if source.is_file():
                archive.write(source, source.relative_to(staging))
    return out


def restore(archive, target):
    target = Path(target).resolve()
    allowed = (ROOT / "work" / "restore").resolve()
    if not target.is_relative_to(allowed) or target == allowed or target.exists():
        raise ValueError("恢复目标必须是work/restore内新的独立子目录，禁止覆盖现有目录")
    with zipfile.ZipFile(archive) as source:
        for item in source.infolist():
            candidate = (target / item.filename).resolve()
            if not candidate.is_relative_to(target):
                raise ValueError("ZIP路径穿越已拦截")
        source.extractall(target)
    manifest = json.loads((target / "snapshot-manifest.json").read_text("utf-8"))
    checks = [
        {"path": entry["path"], "passed": digest(target / entry["path"]) == entry["sha256"]}
        for entry in manifest["entries"]
    ]
    if not all(row["passed"] for row in checks):
        raise ValueError("快照哈希不匹配")
    return {
        "status": "PASS",
        "restore_target": str(target),
        "file_count": len(checks),
        "all_hashes_match": True,
        "at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore", "self-test"])
    parser.add_argument("--archive")
    parser.add_argument("--target")
    args = parser.parse_args()
    if args.action == "backup":
        print(backup())
    elif args.action == "restore":
        print(json.dumps(restore(args.archive, args.target), ensure_ascii=False))
    else:
        snapshot = backup()
        result = restore(
            snapshot, ROOT / "work" / "restore" / datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        )
        result["snapshot"] = str(snapshot)
        (ROOT / "reports/backup_restore_test.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
