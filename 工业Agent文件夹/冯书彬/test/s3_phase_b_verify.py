"""S3 阶段 B · 独立复核器（全部断言基于真实命令/文件/HTTP，不预写结论）。

用法: python test/s3_phase_b_verify.py
输出: test/data/s3_phase_b_verify.json（供证据页渲染与后续审计）
"""

import hashlib
import json
import re
import struct
import subprocess
import tarfile
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
Q = ROOT / "deploy" / "backups" / "db_data_20261130_191242"
BACKUP = ROOT / "deploy" / "backups" / "s3_phase_b_backup_20261201"
LOGS = [
    ROOT / "logs" / "release_prepublish_20261130-221044" / "webapp.log",
    ROOT / "logs" / "release_prepublish_20261201-074703" / "webapp.log",
]
PRIVATE = ("ca-key.pem", "client-key.pem", "private_key.pem", "server-key.pem")
KEEP = ("ca.pem", "client-cert.pem", "public_key.pem", "server-cert.pem")


class PhaseBVerifier:
    """逐项真实复核阶段 B 处置结果；每项记录 pass 与原始证据片段。"""

    def __init__(self):
        """初始化结果容器。"""
        self.cases = []
        self.meta = {"time": datetime.now().isoformat(timespec="seconds")}

    def case(self, name, ok, detail=""):
        """登记一个断言（ok 为真实布尔值，detail 为原始证据）。"""
        self.cases.append({"name": name, "pass": bool(ok),
                           "detail": str(detail)[:400]})
        return bool(ok)

    @staticmethod
    def sha256(p):
        """只读返回文件 SHA256。"""
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    def sums_check(self, filename):
        """在隔离副本内运行系统 sha256sum -c，返回 (OK 数, FAILED 数, 失败行)。"""
        r = subprocess.run(["sha256sum", "-c", filename], cwd=str(Q),
                            capture_output=True, text=True)
        out = r.stdout + r.stderr
        ok = len(re.findall(r": OK$", out, re.M))
        failed = [x.strip() for x in out.splitlines() if "FAILED" in x]
        return ok, len(failed), failed

    def recycle_entries(self):
        """只读扫描 $Recycle.Bin 的 $I 元数据，返回 {原路径: 条数}。"""
        found = {}
        root = Path("C:/$Recycle.Bin")
        if not root.exists():
            return found
        for p in root.rglob("$I*"):
            try:
                b = p.read_bytes()
                if len(b) < 28:
                    continue
                ver = struct.unpack_from("<Q", b, 0)[0]
                if ver == 2:
                    n = struct.unpack_from("<I", b, 24)[0]
                    orig = b[28:28 + n * 2].decode("utf-16-le", "replace").rstrip("\x00")
                else:
                    orig = b[24:].decode("utf-16-le", "replace").split("\x00")[0]
                found[orig] = found.get(orig, 0) + 1
            except Exception:
                continue
        return found

    def run(self):
        """执行全部复核并返回结构化结果。"""
        # 一、销毁证据自身
        ev = json.loads((ROOT / "test/data/s3_phase_b_destroy.json")
                        .read_text(encoding="utf-8"))
        self.case("V01 销毁编排 all_ok", ev.get("all_ok") is True,
                  "aborted=%s" % ev.get("aborted"))
        self.case("V02 前置硬断言(备份/哈希/探针)",
                  ev.get("preconditions", {}).get("ok") is True)
        for key, label in (("batch1_private", "V03 批次1 四私钥"),
                           ("batch2_logs", "V04 批次2 两日志")):
            b = ev.get(key, {})
            rc = [x["rc"] for x in b.get("batches", [])]
            self.case(label + " rc=0 且逐批验证", b.get("all_ok") is True,
                      "rc=%s stopped=%s" % (rc, b.get("stopped_early")))

        # 二、文件现状
        self.case("V05 4 私钥原路径全部消失",
                  all(not (Q / n).exists() for n in PRIVATE))
        self.case("V06 4 证书/公钥仍在",
                  all((Q / n).is_file() for n in KEEP))
        self.case("V07 4 证书/公钥哈希销毁前后未变",
                  ev.get("must_keep_unchanged") is True,
                  json.dumps(ev.get("before", {}).get("must_keep_hashes", {}))[:220])
        self.case("V08 2 日志备份原路径消失",
                  all(not p.exists() for p in LOGS))
        self.case("V09 副本文件数变化 = -4",
                  ev.get("quarantine_count_delta") == -4,
                  str(ev.get("quarantine_count_delta")))

        # 三、校验清单（历史不重写）
        ok1, fail1, lines1 = self.sums_check("SHA256SUMS")
        self.case("V10 原 SHA256SUMS 232 OK / 4 FAILED",
                  ok1 == 232 and fail1 == 4,
                  "OK=%d FAILED=%d %s" % (ok1, fail1, lines1))
        failed_names = [x.split(":")[0].strip() for x in lines1]
        self.case("V11 4 条失败恰为 4 个私钥",
                  sorted(failed_names) == sorted(PRIVATE), failed_names)
        ok2, fail2, lines2 = self.sums_check("SHA256SUMS_PHASE_B")
        self.case("V12 新清单 232 OK / 0 FAILED",
                  ok2 == 232 and fail2 == 0, "OK=%d FAILED=%d" % (ok2, fail2))
        orig = (Q / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        self.case("V13 原清单未改写(仍含 236 条哈希 + 4 私钥条目)",
                  len([x for x in orig if x.strip() and not x.startswith("#")]) == 236
                  and sum(1 for x in orig if any(n in x for n in PRIVATE)) == 4)

        # 四、方案 A 备份
        m = json.loads((BACKUP / "manifest.json").read_text(encoding="utf-8"))
        self.case("V14 非私钥备份 235/235 校验通过",
                  m.get("ok") is True and m.get("verified") == m.get("sha_lines") == 235,
                  "copied=%s verified=%s" % (m.get("copied"), m.get("verified")))
        self.case("V15 备份内零私钥文件 / 零私钥正文",
                  not m.get("private_names_in_backup") and not m.get("private_body_hits"))
        r = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=str(BACKUP),
                            capture_output=True, text=True)
        self.case("V16 备份系统级独立校验 235 OK / 0 FAILED",
                  len(re.findall(r": OK$", r.stdout, re.M)) == 235
                  and "FAILED" not in r.stdout + r.stderr)

        # 五、回收站可恢复性（非永久删除）
        rec = self.recycle_entries()
        priv_recover = [n for n in PRIVATE
                        if any(k.replace("\\", "/").endswith(n) for k in rec)]
        log_recover = [str(p) for p in LOGS
                       if any(k.replace("\\", "/") == str(p).replace("\\", "/")
                              for k in rec)]
        self.case("V17 回收站 4 私钥均有 $I 元数据(可恢复)",
                  len(priv_recover) == 4, priv_recover)
        self.case("V18 回收站 2 日志均有 $I 元数据(可恢复)",
                  len(log_recover) == 2, [Path(x).parent.name for x in log_recover])
        self.meta["recycle_metadata_count"] = len(rec)

        # 六、D4 / D5 / T04
        ret = (ROOT / "deploy/backups/S3_PHASE_B_RETENTION.md")
        self.case("V19 D4 计时卡存在且到期日 2026-12-30 19:12:42",
                  ret.is_file() and "2026-12-30 19:12:42" in
                  ret.read_text(encoding="utf-8"))
        pkgs = sorted((ROOT / "deploy/backups").glob("s3_phase_b_cold_*.tar.gz"))
        safe = False
        if pkgs:
            with tarfile.open(pkgs[-1], "r:gz") as t:
                names = t.getnames()
                bad = [n for n in names if Path(n).name in PRIVATE]
                safe = not bad and any(n.endswith("SHA256SUMS_PHASE_B") for n in names)
            self.meta["cold_package"] = pkgs[-1].name
            self.meta["cold_entries"] = len(names)
        self.case("V20 D5 冷备包存在且包内零私钥", bool(pkgs) and safe,
                  self.meta.get("cold_package", ""))
        purge = (ROOT / "deploy/db_data_purge.sh").read_text(encoding="utf-8")
        # 只判定「以 rm 开头的可执行命令」；注释中的 "绝不 rm -rf" 属于说明文字，
        # 不应被当作实际删除命令（初版断言用子串匹配导致 1 项误报，已修正）。
        rm_cmds = [x for x in purge.splitlines()
                   if re.match(r"^\s*rm\s", x) and not x.lstrip().startswith("#")]
        self.case("V21 purge 默认 dry-run / 无实际 rm 命令 / 仅回收站通道",
                  'MODE="dry-run"' in purge and not rm_cmds
                  and "--apply" in purge
                  and "gio trash" in purge and "trash-put" in purge,
                  "rm_commands=%s" % rm_cmds)
        self.case("V22 purge dry-run 后副本仍完整",
                  Q.is_dir() and sum(1 for _ in Q.rglob("*") if _.is_file()) >= 236)

        # 七、台账与边界
        rt = (Q / "RUNTIME_ASSETS.md").read_text(encoding="utf-8")
        rb = (Q / "ROLLBACK.md").read_text(encoding="utf-8")
        self.case("V23 台账追加处置后状态且原文保留",
                  "阶段 B 处置后状态追加" in rt and "阶段 A 隔离结果" in rt
                  and "私钥完整留在隔离副本内" in rt)
        self.case("V24 回滚说明追加边界且原文保留",
                  "阶段 B 处置后的回滚边界" in rb and "一次反向 `mv`" in rb)
        comp = (ROOT / "deploy/docker-compose.yml").read_text(encoding="utf-8")
        # D3（2026-12-01）已作为独立任务修复：断言改为「无明文 + 已变量注入」。
        self.case("V25 附带发现已由 D3 修复(compose 无明文口令、改变量注入)",
                  "MYSQL_ROOT_PASSWORD=root" not in comp
                  and "MYSQL_PASSWORD=root" not in comp
                  and "${MYSQL_ROOT_PASSWORD:?" in comp
                  and "${MYSQL_PASSWORD:?" in comp)

        # 八、线上未受影响
        online = ""
        try:
            with urllib.request.urlopen(
                    "https://industrial-fault-agent.app.workbuddy.host/"
                    "api/health?sharecode=NOFAOCCA4S", timeout=20) as resp:
                online = json.loads(resp.read().decode("utf-8"))["data"]["version"]
        except Exception as e:
            online = "ERR " + repr(e)[:60]
        self.case("V26 线上应用不受影响仍 1.2.9", online == "1.2.9", online)
        self.meta["online_version"] = online

        passed = sum(1 for c in self.cases if c["pass"])
        return {"schema": "s3.phase_b_verify/v1", "meta": self.meta,
                "passed": passed, "total": len(self.cases),
                "all_passed": passed == len(self.cases), "cases": self.cases}


if __name__ == "__main__":
    out = PhaseBVerifier().run()
    p = ROOT / "test/data/s3_phase_b_verify.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in out["cases"]:
        print(("PASS" if c["pass"] else "FAIL"), c["name"],
              "|", c["detail"][:110])
    print("TOTAL %d/%d all_passed=%s -> %s"
          % (out["passed"], out["total"], out["all_passed"], p))
