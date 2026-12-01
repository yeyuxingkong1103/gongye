"""工单06 / B4：SQLite 数据持久化、备份与迁移工具（仅标准库）。

解决的问题：单文件 `data/app.db` 在「重新发布沙箱目录重建」时会丢失用户
注册账号、诊断 Trace 与工单。本模块提供三条真实可执行的路径：

    1. snapshot()  —— SQLite 在线热备（backup API），带 SHA256SUMS 与 LATEST；
    2. export()/import_snapshot() —— 业务数据 JSON 导出/增量导入，
       用于「发布前导出 → 发布后 seed 重建 → 导入」的跨沙箱迁移；
    3. restore()   —— 校验完整备份后整库恢复（需先停服务）。

诚实边界：托管平台未提供持久化卷时，沙箱重建仍会清空应用目录；
    本工具不声称能自动保住线上数据，迁移需运维按 deploy/webapp_*.sh 执行。
导出内容不含明文口令（仅 password_hash/salt）与会话 token（sessions 不导出），
避免把登录凭据随备份扩散。
"""
import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from app.config import AppConfig

# 业务表：由用户运行时产生；种子表（knowledge/questions/badcases）由 seed.json 重建。
# B6：audit_events 的 detail/path 已经脱敏、actor 仅用户名，导出不含明文凭据，
#     纳入跨发布迁移，避免审计链在沙箱重建后断裂。
BUSINESS_TABLES = ("users", "workorders", "traces", "trace_spans",
                   "request_logs", "audit_events")
SCHEMA_TAG = "industrial.webapp.backup/v1"


class DataBackupManager:
    """备份管理器：热备 / 导出 / 导入 / 恢复 / 校验 / 列举。"""

    def __init__(self, config=None, backup_dir=None):
        """初始化。

        参数:
            config: AppConfig 实例，缺省从环境变量构造。
            backup_dir: 备份根目录 Path，缺省 config.backup_dir。
        """
        self.config = config or AppConfig.from_env()
        self.dir = Path(backup_dir) if backup_dir else self.config.backup_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.latest = self.dir / "LATEST"

    # ---------- 基础工具 ----------
    @staticmethod
    def _stamp() -> str:
        """返回秒级时间戳字符串（备份目录名）。"""
        return datetime.now().strftime("%Y%m%d_%H%M%S")

    @staticmethod
    def _sha(path: Path) -> str:
        """计算文件 SHA256 十六进制摘要。"""
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def _connect(self, path=None):
        """打开 SQLite 连接（带 Row 工厂）。"""
        conn = sqlite3.connect(str(path or self.config.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _counts(self, conn) -> dict:
        """统计 9 张表行数，写入备份清单便于核对。"""
        names = [r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {n: conn.execute("SELECT COUNT(*) FROM %s" % n).fetchone()[0]
                for n in names}

    def _write_meta(self, dest: Path, kind: str, files: list, extra: dict):
        """写 manifest.json + SHA256SUMS + LATEST 指针（统一归档约定）。"""
        sums = "".join("%s  %s\n" % (self._sha(dest / f), f) for f in files)
        (dest / "SHA256SUMS").write_text(sums, encoding="utf-8")
        meta = {"schema": SCHEMA_TAG, "kind": kind,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "source_db": str(self.config.db_path), "files": files,
                "extra": extra}
        (dest / "manifest.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        self.latest.write_text(dest.name, encoding="utf-8")

    # ---------- 1) 在线热备 ----------
    def snapshot(self, force=False) -> dict:
        """SQLite 在线热备；同内容且 5 分钟内已有备份则幂等跳过。

        参数:
            force: True 时强制生成新备份（忽略幂等判断）。
        返回:
            dict，含备份目录、校验和、各表行数、是否跳过。
        """
        src = self.config.db_path
        if not src.is_file():
            return {"skipped": True, "reason": "source_db_not_exists"}
        src_hash = self._sha(src)
        if not force and self.latest.is_file():
            prev = self.dir / self.latest.read_text(encoding="utf-8").strip()
            mf = prev / "manifest.json"
            if mf.is_file():
                old = json.loads(mf.read_text(encoding="utf-8"))
                same = old.get("extra", {}).get("source_sha256") == src_hash
                age = (datetime.now() - datetime.fromisoformat(
                    old["created_at"])).total_seconds()
                if same and age < 300:
                    return {"skipped": True, "reason": "identical_backup_recent",
                            "backup_dir": str(prev)}
        dest = self.dir / ("db_" + self._stamp())
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / "app.db"
        con_src, con_dst = self._connect(), sqlite3.connect(str(target))
        try:
            with con_dst:
                con_src.backup(con_dst)  # 官方在线热备 API，不锁死正在服务的库
        finally:
            con_src.close()
            con_dst.close()
        with self._connect(target) as chk:
            counts = self._counts(chk)
            integrity = chk.execute("PRAGMA integrity_check").fetchone()[0]
        self._write_meta(dest, "snapshot", ["app.db"], {
            "source_sha256": src_hash, "backup_sha256": self._sha(target),
            "table_counts": counts, "integrity_check": integrity})
        return {"skipped": False, "backup_dir": str(dest),
                "source_sha256": src_hash, "backup_sha256": self._sha(target),
                "table_counts": counts, "integrity_check": integrity}

    # ---------- 2) 业务数据导出 / 导入 ----------
    def export(self, out_path=None) -> dict:
        """导出业务表为 JSON（可跨沙箱迁移），附内容 checksum。

        参数:
            out_path: 输出文件路径，缺省 backups/business_<时间戳>.json。
        返回:
            dict，含输出路径、各表条数、checksum。
        """
        dest = Path(out_path) if out_path else \
            self.dir / ("business_" + self._stamp() + ".json")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tables, counts = {}, {}
        with self._connect() as conn:
            for name in BUSINESS_TABLES:
                rows = [dict(r) for r in conn.execute(
                    "SELECT * FROM %s" % name)]
                tables[name] = rows
                counts[name] = len(rows)
        payload = {"schema": SCHEMA_TAG, "kind": "business_export",
                   "created_at": datetime.now().isoformat(timespec="seconds"),
                   "source_db": str(self.config.db_path),
                   "excluded": ["sessions(含登录 token)", "种子表(由 seed.json 重建)"],
                   "tables": tables, "counts": counts}
        checksum = hashlib.sha256(json.dumps(
            tables, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        payload["checksum"] = checksum
        dest.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                        encoding="utf-8")
        return {"out": str(dest), "counts": counts, "checksum": checksum,
                "bytes": dest.stat().st_size}

    def import_snapshot(self, src_path) -> dict:
        """导入业务数据（INSERT OR IGNORE 增量合并，不覆盖现有数据）。

        参数:
            src_path: export() 产出的 JSON 路径。
        返回:
            dict，含 checksum 校验结果、各表新增/跳过行数、导入前备份路径。
        """
        path = Path(src_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        expect = data.get("checksum")
        actual = hashlib.sha256(json.dumps(
            data["tables"], ensure_ascii=False, sort_keys=True
        ).encode("utf-8")).hexdigest()
        if expect != actual:
            return {"ok": False, "reason": "checksum_mismatch",
                    "expected": expect, "actual": actual}
        pre = self.snapshot(force=True)  # 导入前强制留一份可回滚的完整备份
        inserted, skipped = {}, {}
        with self._connect() as conn:
            for name in BUSINESS_TABLES:
                rows = data["tables"].get(name, [])
                cols = [r["name"] for r in conn.execute(
                    "PRAGMA table_info(%s)" % name)]
                sql = "INSERT OR IGNORE INTO %s (%s) VALUES (%s)" % (
                    name, ",".join(cols), ",".join("?" * len(cols)))
                ok = 0
                for row in rows:
                    cur = conn.execute(sql, [row.get(c) for c in cols])
                    ok += cur.rowcount
                inserted[name] = ok
                skipped[name] = len(rows) - ok
            conn.commit()
            after = self._counts(conn)
        return {"ok": True, "source": str(path), "pre_backup": pre.get("backup_dir"),
                "inserted": inserted, "skipped": skipped, "table_counts": after}

    # ---------- 3) 整库恢复 / 校验 / 列举 ----------
    def restore(self, backup_dir) -> dict:
        """校验备份后整库覆盖恢复（调用方须先停服务）。

        参数:
            backup_dir: snapshot() 产出的备份目录。
        返回:
            dict，含校验结果、恢复前旧库另存路径、恢复后完整性检查结果。
        """
        dest = Path(backup_dir)
        check = self.verify(dest)
        if not check["ok"]:
            return {"ok": False, "reason": "verify_failed", "verify": check}
        src = dest / "app.db"
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        saved = ""
        if self.config.db_path.is_file():
            saved = str(self.dir / ("pre_restore_" + self._stamp() + ".db"))
            shutil.copy2(self.config.db_path, saved)
        shutil.copy2(src, self.config.db_path)
        with self._connect() as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            counts = self._counts(conn)
        return {"ok": True, "from": str(dest), "old_db_saved": saved,
                "integrity_check": integrity, "table_counts": counts}

    def verify(self, backup_dir=None) -> dict:
        """校验备份 SHA256SUMS 与备份库完整性；缺省校验 LATEST。"""
        dest = Path(backup_dir) if backup_dir else \
            self.dir / self.latest.read_text(encoding="utf-8").strip()
        sums = dest / "SHA256SUMS"
        if not sums.is_file() or not (dest / "app.db").is_file():
            return {"ok": False, "reason": "missing_files", "backup_dir": str(dest)}
        checked = []
        for line in sums.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            hexdigest, name = line.split(None, 1)
            good = self._sha(dest / name.strip()) == hexdigest
            checked.append({"file": name.strip(), "ok": good})
        with self._connect(dest / "app.db") as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        return {"ok": all(c["ok"] for c in checked) and integrity == "ok",
                "backup_dir": str(dest), "checks": checked,
                "integrity_check": integrity}

    def list(self) -> dict:
        """列举全部备份目录（名称、类型、时间、文件数）。"""
        items = []
        for d in sorted(self.dir.iterdir(), reverse=True):
            if not d.is_dir():
                continue
            mf = d / "manifest.json"
            kind = json.loads(mf.read_text(encoding="utf-8"))["kind"] if mf.is_file() \
                else "unknown"
            items.append({"name": d.name, "kind": kind,
                          "files": len([p for p in d.iterdir() if p.is_file()])})
        files = [{"name": p.name, "bytes": p.stat().st_size}
                 for p in sorted(self.dir.glob("business_*.json"), reverse=True)]
        return {"backup_dir": str(self.dir),
                "latest": self.latest.read_text(encoding="utf-8").strip()
                if self.latest.is_file() else None,
                "snapshots": items, "exports": files}


class BackupCli:
    """CLI 分派：backup/export/import/restore/verify/list，输出 JSON。"""

    @staticmethod
    def main() -> None:
        """入口：python data_backup.py <action> [path]。"""
        ap = argparse.ArgumentParser(description="B4 数据备份与迁移工具")
        ap.add_argument("action", choices=["backup", "export", "import",
                                           "restore", "verify", "list"])
        ap.add_argument("path", nargs="?", default="")
        ap.add_argument("--force", action="store_true", help="backup 忽略幂等跳过")
        args = ap.parse_args()
        mgr = DataBackupManager()
        actions = {
            "backup": lambda: mgr.snapshot(force=args.force),
            "export": lambda: mgr.export(args.path or None),
            "import": lambda: mgr.import_snapshot(args.path),
            "restore": lambda: mgr.restore(args.path),
            "verify": lambda: mgr.verify(args.path or None),
            "list": lambda: mgr.list(),
        }
        print(json.dumps(actions[args.action](), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    BackupCli.main()
