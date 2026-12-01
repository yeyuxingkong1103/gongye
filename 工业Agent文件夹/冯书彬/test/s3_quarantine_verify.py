#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3 阶段 A 独立复核器：不依赖隔离脚本自述，重新读取文件系统与系统命令验证。

检查源路径消失、隔离副本完整、逐文件 SHA256、系统 sha256sum -c、私钥与
scadalts 资产保全、证据 JSON 一致性、幂等性与历史文件未改写。
结果写 test/data/s3_quarantine_verify.json，不预写任何数字。
用法: python test/s3_quarantine_verify.py
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path


class S3QuarantineVerifier:
    """阶段 A 第三方复核器（只读 + 一次幂等脚本调用，不移动/删除任何文件）。

    参数:
        root: 项目根目录 Path。
    """

    def __init__(self, root: Path):
        self.root = root
        self.evidence = root / "test" / "data" / "s3_db_data_quarantine.json"
        self.data = json.loads(self.evidence.read_text(encoding="utf-8"))
        self.target = root / self.data["target"]
        self.results = []

    def case(self, name: str, ok: bool, detail) -> None:
        """登记一条检查项。参数: name 名称；ok 是否通过；detail 实测详情。"""
        self.results.append({"name": name, "passed": bool(ok),
                             "detail": str(detail)[:220]})
        print("%s %-38s %s" % ("PASS" if ok else "FAIL", name, str(detail)[:120]))

    @staticmethod
    def _sha256(path: Path) -> str:
        """分块计算文件 SHA256，返回 64 位十六进制摘要。"""
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def _sums_lines(self) -> list:
        """读取 SHA256SUMS 的有效哈希行（跳过 # 注释），返回 [(digest, rel)]。"""
        out = []
        for line in (self.target / "SHA256SUMS").read_text(
                encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                digest, rel = line.split(None, 1)
                out.append((digest, rel.strip()))
        return out

    def _system_check(self) -> dict:
        """调用 Git Bash 的 sha256sum -c 做系统级独立校验。

        返回: {"ok": int, "failed": int, "warnings": int, "rc": int}。
        """
        r = subprocess.run("sha256sum -c SHA256SUMS", shell=True,
                           cwd=str(self.target), capture_output=True, text=True)
        return {"ok": sum(1 for x in r.stdout.splitlines() if x.endswith(": OK")),
                "failed": sum(1 for x in r.stdout.splitlines() if "FAILED" in x),
                "warnings": sum(1 for x in r.stderr.splitlines()
                                if "WARNING" in x),
                "rc": r.returncode}

    def _git_clean(self, rel: str) -> bool:
        """检查指定历史文件在 git 工作区中未被修改。"""
        r = subprocess.run(["git", "status", "--porcelain", "--", rel],
                           cwd=str(self.root), capture_output=True, text=True)
        return r.returncode == 0 and not r.stdout.strip()

    def run(self) -> dict:
        """执行全部 16 项复核并落盘 JSON，返回汇总 dict。"""
        d = self.data
        src = self.root / "deploy" / "db_data"
        self.case("01 原路径 deploy/db_data 已消失", not src.exists(),
                  "exists=%s" % src.exists())
        self.case("02 隔离副本目录存在", self.target.is_dir(), str(self.target))
        pointer = (self.root / "deploy" / "backups" /
                   "DB_DATA_QUARANTINE_LATEST")
        pv = pointer.read_text(encoding="utf-8").strip() if pointer.is_file() else ""
        self.case("03 LATEST 指针指向本次隔离副本", pv == self.target.name, pv)
        files = [p for p in self.target.rglob("*") if p.is_file()]
        self.case("04 隔离副本文件数 = 237 + 3 证据", len(files) == 240,
                  "actual=%d (原始237 + SHA256SUMS/RUNTIME_ASSETS/ROLLBACK)" % len(files))
        total = sum(p.stat().st_size for p in files)
        self.case("05 原始数据字节数一致", total >= d["total_bytes"] and
                  total - d["total_bytes"] < 100000,
                  "total=%d (>= %d, 差额为3个小证据文件)" % (total, d["total_bytes"]))
        sums = self._sums_lines()
        raw = (self.target / "SHA256SUMS").read_bytes()
        self.case("06 SHA256SUMS 为 LF 且 236 条有效",
                  len(sums) == 236 and b"\r\n" not in raw,
                  "rows=%d CRLF=%s" % (len(sums), b"\r\n" in raw))
        bad = [rel for digest, rel in sums
               if not (self.target / rel).is_file()
               or self._sha256(self.target / rel) != digest]
        self.case("07 Python 独立重算 236 个哈希全匹配", not bad,
                  "mismatched=%d %s" % (len(bad), bad[:2]))
        sc = self._system_check()
        self.case("08 系统 sha256sum -c 236 OK / 0 FAILED",
                  sc["ok"] == 236 and sc["failed"] == 0 and sc["rc"] == 0,
                  "ok=%d failed=%d warnings=%d rc=%d" % (
                      sc["ok"], sc["failed"], sc["warnings"], sc["rc"]))
        self.case("09 JSON 清单摘要与文件实际哈希一致",
                  d["sha256sums_sha256"] ==
                  self._sha256(self.target / "SHA256SUMS"),
                  d["sha256sums_sha256"][:16] + "...")
        specials = d["special_files"]
        sp_ok = all((self.target / s["rel"]).is_file() and
                    (self.target / s["rel"]).stat().st_size == s["size"]
                    for s in specials)
        self.case("10 socket 特殊文件随整体保留", sp_ok,
                  "special=%s" % [s["rel"] for s in specials])
        keys = d["private_keys"]
        self.case("11 4 个私钥仍在隔离副本（阶段A零删除）",
                  len(keys) == 4 and all((self.target / k).is_file() for k in keys),
                  "keys=%s" % keys)
        scada = [p for p in (self.target / "scadalts").rglob("*") if p.is_file()]
        self.case("12 scadalts 56 张表空间文件完整", len(scada) == 56,
                  "files=%d (唯一不可重建资产)" % len(scada))
        v = d["verification"]
        self.case("13 证据 JSON 关键字段自洽",
                  d["deleted_files"] == 0 and not d["compressed"] and
                  d["source_absent"] and v["all_ok"] and
                  v["checked"] == 237 and v["matched"] == 237,
                  "deleted=0 checked=%d matched=%d all_ok=%s" % (
                      v["checked"], v["matched"], v["all_ok"]))
        r = subprocess.run(
            [sys.executable, str(self.root / "coding" /
                                 "s3_db_data_quarantine.py"),
             "--root", str(self.root)], capture_output=True, text=True)
        idem = any("already_quarantined" in x for x in r.stdout.splitlines())
        self.case("14 隔离脚本幂等重跑不二次移动", idem and r.returncode == 0,
                  "rc=%d status=%s" % (r.returncode,
                                       "already_quarantined" if idem else "other"))
        self.case("15 design/manifest.json 历史快照未改写",
                  self._git_clean("design/manifest.json"), "git status 干净")
        compose = (self.root / "deploy" / "docker-compose.yml").read_text(
            encoding="utf-8")
        self.case("16 compose 仍挂载 ./db_data（下次重建空库）",
                  "./db_data:/var/lib/mysql" in compose,
                  "挂载配置保持不变，未启动容器")
        passed = sum(1 for x in self.results if x["passed"])
        out = {"schema": "s3.quarantine_verify/v1",
               "time": datetime.now().isoformat(timespec="seconds"),
               "target": d["target"],
               "passed": passed, "total": len(self.results),
               "conclusion": "PASS" if passed == len(self.results) else "FAIL",
               "system_sha256sum": sc, "checks": self.results}
        (self.root / "test" / "data" / "s3_quarantine_verify.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("SUMMARY %d/%d %s" % (passed, len(self.results), out["conclusion"]))
        return out


if __name__ == "__main__":
    result = S3QuarantineVerifier(
        Path(__file__).resolve().parent.parent).run()
    raise SystemExit(0 if result["conclusion"] == "PASS" else 1)
