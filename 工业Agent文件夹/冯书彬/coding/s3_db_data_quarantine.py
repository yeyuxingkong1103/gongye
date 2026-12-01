#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3 阶段 A：deploy/db_data 物理冷备隔离器（可逆、零删除）。

职责: 把 MySQL 8.0.32 运行时数据目录整体移动到 deploy/backups/ 隔离区，
      移动前后逐文件校验，并编排证据产物写入（见 s3_quarantine_artifacts.py）。
边界: 不删除、不压缩、不销毁私钥、不启动/停止容器、不改写历史 manifest.json。
用法: python coding/s3_db_data_quarantine.py [--root <项目根>] [--dry-run]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from s3_quarantine_artifacts import ArtifactWriter


class DbDataQuarantine:
    """阶段 A 隔离执行器：只读盘点 → 生成清单 → 整体移动 → 全量校验 → 落证据。

    参数:
        root: 项目根目录 Path（其下须存在 deploy/db_data，或已完成隔离）。
        dry_run: True 时只做只读盘点并输出计划，不移动任何文件。
    """

    def __init__(self, root: Path, dry_run: bool = False):
        self.root = root
        self.dry_run = dry_run
        self.source = root / "deploy" / "db_data"
        self.backups = root / "deploy" / "backups"
        self.evidence = root / "test" / "data" / "s3_db_data_quarantine.json"
        self.ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.target = self.backups / ("db_data_%s" % self.ts)
        self.writer = ArtifactWriter(root, self.target, self.source, self.evidence)

    # ---------------- 基础工具 ----------------

    @staticmethod
    def _log(msg: str) -> None:
        """打印带时间戳的结构化日志，供 bash 入口 tee 落盘。"""
        print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)

    @staticmethod
    def _digest(path: Path) -> tuple:
        """计算文件 SHA256；无法按字节读取的特殊文件返回稳定元数据指纹。

        参数: path: 待处理文件路径。
        返回: (digest, kind)；kind="file" 为真实内容哈希（进 SHA256SUMS），
              kind="special"（如 0 字节 unix socket）仅按存在性+大小校验。
        """
        try:
            h = hashlib.sha256()
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            return h.hexdigest(), "file"
        except OSError:
            st = path.stat()
            meta = "SPECIAL_FILE\0%s\0%d\0%d" % (path.name, st.st_size, st.st_mtime_ns)
            return hashlib.sha256(meta.encode("utf-8")).hexdigest(), "special"

    @classmethod
    def _collect(cls, base: Path) -> list:
        """递归采集目录下所有文件的相对路径、字节数、摘要与类型。

        参数: base: 采集根目录。
        返回: [{"rel","size","sha256","kind"}, ...]，按相对路径排序。
        """
        rows = []
        for p in sorted(base.rglob("*"), key=lambda x: x.as_posix()):
            if p.is_file():
                digest, kind = cls._digest(p)
                rows.append({"rel": p.relative_to(base).as_posix(),
                             "size": p.stat().st_size,
                             "sha256": digest, "kind": kind})
        return rows

    # ---------------- 预检 ----------------

    def _docker_probe(self) -> str:
        """只读探测 mysql 容器是否运行；docker 不可用返回 unavailable。

        返回: "true" / "false" / "unavailable"；运行中禁止移动，避免文件句柄占用。
        """
        try:
            r = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Running}}", "mysql"],
                capture_output=True, text=True, timeout=8)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip().lower()
            return "unavailable"
        except Exception:
            return "unavailable"

    def precheck(self) -> dict:
        """只读盘点 + 安全前置检查，不修改任何文件。

        返回: 含 rows/file_count/total_bytes/special_files/pem_files/top_dirs 的 dict；
              source 已不存在时返回 {"source_exists": False} 交给幂等分支。
        """
        if not self.backups.parent.is_dir():
            raise RuntimeError("项目 deploy 目录不存在: %s" % self.backups.parent)
        state = self._docker_probe()
        self._log("docker mysql state=%s" % state)
        if state == "true":
            raise RuntimeError("mysql 容器仍在运行，请先停止后再隔离（本脚本不代停容器）")
        if not self.source.exists():
            return {"source_exists": False, "docker": state}
        rows = self._collect(self.source)
        dirs = {}
        for row in rows:
            top = row["rel"].split("/")[0] if "/" in row["rel"] else "<root>"
            d = dirs.setdefault(top, [0, 0])
            d[0] += 1
            d[1] += row["size"]
        pems = [r["rel"] for r in rows if r["rel"].endswith(".pem")]
        special = [{"rel": r["rel"], "size": r["size"], "reason": "unix socket/不可字节读取"}
                   for r in rows if r["kind"] == "special"]
        info = {"source_exists": True, "docker": state, "rows": rows,
                "file_count": len(rows),
                "total_bytes": sum(r["size"] for r in rows),
                "pem_files": pems,
                "private_keys": [p for p in pems
                                 if Path(p).name in ArtifactWriter.PRIVATE_KEYS],
                "special_files": special,
                "top_dirs": {k: {"files": v[0], "bytes": v[1]}
                             for k, v in dirs.items()}}
        self._log("source files=%d bytes=%d pems=%d private_keys=%d specials=%d"
                  % (info["file_count"], info["total_bytes"], len(pems),
                     len(info["private_keys"]), len(special)))
        return info

    # ---------------- 幂等分支 ----------------

    def _already(self) -> dict:
        """源目录已不存在时校验既有隔离副本，避免重复移动或覆盖历史证据。

        返回: status=already_quarantined 的结果 dict；校验不通过抛异常。
        """
        pf = self.backups / ArtifactWriter.POINTER
        if not pf.is_file():
            raise RuntimeError("deploy/db_data 不存在且无 %s 指针，状态异常"
                               % ArtifactWriter.POINTER)
        target = self.backups / pf.read_text(encoding="utf-8").strip()
        sums = target / "SHA256SUMS"
        if not target.is_dir() or not sums.is_file():
            raise RuntimeError("隔离副本或清单缺失: %s" % target)
        expected = {}
        for line in sums.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                digest, rel = line.split(None, 1)
                expected[rel.strip()] = digest
        actual = {r["rel"]: r for r in self._collect(target)}
        bad = [k for k, v in expected.items()
               if k not in actual or actual[k]["sha256"] != v]
        ev = {}
        if self.evidence.is_file():
            ev = json.loads(self.evidence.read_text(encoding="utf-8"))
        specials = ev.get("special_files", [])
        bad += [s["rel"] for s in specials if s["rel"] not in actual]
        if bad:
            raise RuntimeError("既有隔离副本校验失败，样例: %s" % bad[:3])
        self._log("already quarantined: %s (%d hashed + %d specials verified)"
                  % (target, len(expected), len(specials)))
        return {"status": "already_quarantined", "target": str(target),
                "source_absent": True, "all_ok": True,
                "file_count": ev.get("file_count", len(expected) + len(specials)),
                "total_bytes": ev.get("total_bytes"),
                "hashed_files": len(expected),
                "note": "幂等重复执行，未改动任何文件"}

    # ---------------- 移动与校验 ----------------

    def _move(self) -> None:
        """整体移动源目录到隔离区（同盘 rename，毫秒级且可回滚）。

        不删除任何文件；若存在进程占用，rename 抛异常且不产生部分移动。
        """
        self.backups.mkdir(parents=True, exist_ok=True)
        if self.target.exists():
            raise RuntimeError("目标已存在，拒绝覆盖: %s" % self.target)
        self._log("mv %s -> %s" % (self.source, self.target))
        shutil.move(str(self.source), str(self.target))

    @classmethod
    def _verify(cls, target: Path, before: list) -> dict:
        """移动后逐文件复核：普通文件比 SHA256，特殊文件比存在性+大小。

        参数: target: 隔离副本目录；before: 移动前采集的清单。
        返回: 含 checked/found/matched/mismatched/all_ok 的校验结果 dict。
        """
        after = {r["rel"]: r for r in cls._collect(target)}
        bad = []
        for row in before:
            got = after.get(row["rel"])
            if not got:
                bad.append(row["rel"] + ":missing")
            elif got["size"] != row["size"]:
                bad.append(row["rel"] + ":size")
            elif row["kind"] == "file" and got["sha256"] != row["sha256"]:
                bad.append(row["rel"] + ":hash")
            elif row["kind"] == "special" and got["kind"] != "special":
                bad.append(row["rel"] + ":kind")
        return {"checked": len(before), "found": len(after),
                "matched": len(before) - len(bad), "mismatched": len(bad),
                "mismatch_samples": bad[:5],
                "all_ok": not bad and len(after) == len(before)}

    # ---------------- 主流程 ----------------

    def run(self) -> dict:
        """执行阶段 A；返回结构化结果 dict，异常向上抛由 main 汇总。"""
        info = self.precheck()
        if not info["source_exists"]:
            return self._already()
        if self.dry_run:
            self._log("DRY-RUN 计划: mv -> %s (%d files, %d bytes, 0 deleted)"
                      % (self.target, info["file_count"], info["total_bytes"]))
            return {"status": "dry_run", "target": str(self.target),
                    "file_count": info["file_count"],
                    "total_bytes": info["total_bytes"], "all_ok": True}

        before = info["rows"]
        self._move()
        verify = self._verify(self.target, before)
        self._log("verify %d/%d all_ok=%s" % (
            verify["matched"], verify["checked"], verify["all_ok"]))
        if not verify["all_ok"]:
            raise RuntimeError("移动后校验失败，请按 ROLLBACK.md 人工核查（未删除任何文件）")
        paths = self.writer.write_all(info, verify, info["docker"])
        self._log("artifacts " + json.dumps(paths, ensure_ascii=False))
        self._log("source_absent=%s deleted=0 compressed=false"
                  % (not self.source.exists()))
        return {"status": "quarantined", "target": str(self.target),
                "file_count": info["file_count"], "total_bytes": info["total_bytes"],
                "all_ok": True, "source_absent": not self.source.exists(),
                "artifacts": paths}


def main(argv=None) -> int:
    """CLI 入口：解析参数、执行隔离、打印 RESULT 摘要。

    返回: 进程退出码 0 成功 / 1 校验失败 / 2 异常。
    """
    ap = argparse.ArgumentParser(description="S3 阶段 A db_data 隔离（可逆零删除）")
    ap.add_argument("--root", default=None, help="项目根目录，默认取脚本上级目录")
    ap.add_argument("--dry-run", action="store_true", help="只盘点不移动")
    ap.add_argument("--normalize-sums", action="store_true",
                    help="把既有隔离副本的 SHA256SUMS 规范为 LF 并同步 JSON 摘要")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent
    try:
        if args.normalize_sums:
            pf = root / "deploy" / "backups" / ArtifactWriter.POINTER
            if not pf.is_file():
                raise RuntimeError("无隔离指针，无法规范化")
            target = root / "deploy" / "backups" / pf.read_text(
                encoding="utf-8").strip()
            writer = ArtifactWriter(root, target, root / "deploy" / "db_data",
                                    root / "test" / "data" /
                                    "s3_db_data_quarantine.json")
            print("NORMALIZE " + json.dumps(writer.normalize_sums(),
                                           ensure_ascii=False))
            return 0
        r = DbDataQuarantine(root, args.dry_run).run()
        keys = ("status", "target", "file_count", "total_bytes",
                "all_ok", "source_absent")
        print("RESULT " + json.dumps({k: r.get(k) for k in keys}, ensure_ascii=False))
        return 0 if (r.get("all_ok") or r.get("status") in
                     ("dry_run", "already_quarantined")) else 1
    except Exception as exc:
        print("ERROR %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
