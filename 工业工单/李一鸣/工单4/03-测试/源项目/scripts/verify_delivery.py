"""Verify the copied source set and write a D-drive delivery manifest."""

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(r"C:\Users\35663\Desktop\人工智能NLP-工业设备故障智能诊断与工单管理Agent")
COPY = ROOT / "原始资料"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    rows = []
    mismatches = []
    for source in sorted(SOURCE.rglob("*")):
        if not source.is_file():
            continue
        relative = source.relative_to(SOURCE)
        target = COPY / relative
        row = {
            "path": relative.as_posix(),
            "bytes": source.stat().st_size,
            "source_sha256": sha256(source),
            "copied": target.exists(),
        }
        row["copy_sha256"] = sha256(target) if target.exists() else None
        row["match"] = row["copied"] and row["source_sha256"] == row["copy_sha256"]
        rows.append(row)
        if not row["match"]:
            mismatches.append(row["path"])
    zips = []
    for zip_path in sorted(COPY.rglob("*.zip")):
        with zipfile.ZipFile(zip_path) as archive:
            names = [item.filename for item in archive.infolist() if not item.is_dir()]
        zips.append(
            {
                "zip": str(zip_path.relative_to(ROOT)),
                "entries": len(names),
                "sha256": sha256(zip_path),
                "note": "仅核对压缩包完整性清单；解压副本在 vendor/knowledge_base/source。",
            }
        )
    all_files = []
    skip = {".venv", "vendor", "原始资料", "work"}
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in skip for part in path.relative_to(ROOT).parts):
            continue
        all_files.append({"path": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size})
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_root": str(SOURCE),
        "copy_root": str(COPY),
        "source_file_count": len(rows),
        "source_bytes": sum(row["bytes"] for row in rows),
        "all_sha256_match": not mismatches,
        "mismatches": mismatches,
        "sources": rows,
        "zip_inventory": zips,
        "delivery_file_count_excluding_large_source_dirs": len(all_files),
        "delivery_bytes_excluding_large_source_dirs": sum(row["bytes"] for row in all_files),
        "scope_note": "排除 vendor、原始资料、work、.venv 的大文件目录统计；它们仍完整保留在 D 盘。",
    }
    (ROOT / "reports" / "delivery_manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "source_file_count",
                    "source_bytes",
                    "all_sha256_match",
                    "mismatches",
                    "zip_inventory",
                    "delivery_file_count_excluding_large_source_dirs",
                )
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if mismatches:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
