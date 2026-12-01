#!/usr/bin/env python3
"""SQLite WAL一致性备份与停机恢复，备份含var中的演示密码，权限必须受控。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile


def digest(path):
    value = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def check(path):
    with sqlite3.connect(path) as db:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(result)
        return {row[0]: db.execute('SELECT count(*) FROM "' + row[0].replace('"', '""') + '"').fetchone()[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore", "verify"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    root = Path(__file__).resolve().parents[2]
    os.chdir(root)
    url = os.getenv("WO04_DATABASE_URL", "sqlite:///" + str(root / "var/wo04.db"))
    if not url.startswith("sqlite:///"):
        raise SystemExit("生产Postgres使用部署/scripts/production-backup.sh")
    source = Path(url.removeprefix("sqlite:///"))
    dest = args.directory.resolve()
    if args.action == "backup":
        if not source.is_file():
            raise SystemExit("数据库不存在，拒绝创建空备份")
        if dest.exists():
            raise SystemExit("备份目录已存在，拒绝覆盖")
        dest.mkdir(parents=True, mode=0o700)
        with sqlite3.connect(source) as src, sqlite3.connect(dest / "database.sqlite") as out:
            src.backup(out)
        # 密码文件与附件一起保留，但数据库使用独立backup API快照。
        shutil.copytree(root / "var", dest / "var", ignore=shutil.ignore_patterns("*.db*", "*.sqlite*", "*.pid", "*.log"))
        manifest = {"tables": check(dest / "database.sqlite"), "files": {}}
        for path in dest.rglob("*"):
            if path.is_file():
                manifest["files"][str(path.relative_to(dest))] = digest(path)
        (dest / "manifest.json").write_text(json.dumps(manifest, indent=2))
    manifest = json.loads((dest / "manifest.json").read_text())
    for name, sha in manifest["files"].items():
        path = (dest / name).resolve()
        if not path.is_relative_to(dest) or digest(path) != sha:
            raise SystemExit("备份哈希校验失败")
    if check(dest / "database.sqlite") != manifest["tables"]:
        raise SystemExit("备份行数校验失败")
    if args.action == "restore":
        if (root / "var/api.pid").exists():
            raise SystemExit("必须先stop，确认没有外部写入进程后恢复")
        source.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=source.parent, delete=False) as temp:
            staged = Path(temp.name)
        shutil.copy2(dest / "database.sqlite", staged)
        check(staged)
        for suffix in ("-wal", "-shm"):
            Path(str(source) + suffix).unlink(missing_ok=True)
        os.replace(staged, source)
        shutil.copytree(dest / "var", root / "var", dirs_exist_ok=True)
        if check(source) != manifest["tables"]:
            raise SystemExit("恢复后行数不一致")
    print(json.dumps({"action": args.action, "verified": True, "directory": str(dest)}))


if __name__ == "__main__":
    main()
