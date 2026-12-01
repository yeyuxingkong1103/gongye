"""S3 阶段 B · T01/D3 销毁编排器（方案 A）。

前置：NonSecretBackup 已 ok=True；回收站探针已 ok=True。
动作：分两批把 4 个私钥 + 2 个日志备份送入 Windows 回收站，逐批验证；
      随后生成「阶段 B 处置后」校验清单（原 SHA256SUMS 不改写）。
铁律：任何文件都只经 RecycleBinSender（FOF_ALLOWUNDO），绝不永久删除。
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path

from s3_phase_b_recycle import RecycleBinSender
from s3_phase_b_backup import NonSecretBackup


class PhaseBDestroyer:
    """执行 D3 销毁并产出可独立复核的证据。

    参数:
        root: 项目根（Path）。
        quarantine: 隔离副本目录（Path）。
        backup_dir: 方案 A 备份目录（Path）。
        log_files: 关联日志备份文件路径列表。
    """

    PRIVATE_NAMES = (
        "ca-key.pem", "client-key.pem", "private_key.pem", "server-key.pem",
    )
    MUST_KEEP = (
        "ca.pem", "client-cert.pem", "public_key.pem", "server-cert.pem",
    )

    def __init__(self, root, quarantine, backup_dir, log_files):
        """初始化路径与证据容器。"""
        self.root = Path(root)
        self.quarantine = Path(quarantine)
        self.backup_dir = Path(backup_dir)
        self.log_files = [Path(p) for p in log_files]
        self.sender = RecycleBinSender(max_batch=10)
        self.evidence = {"schema": "s3.phase_b_destroy/v1",
                        "time": datetime.now().isoformat(timespec="seconds")}

    @staticmethod
    def sha256(path):
        """返回文件 SHA256（只读，流式）。"""
        h = hashlib.sha256()
        with Path(path).open("rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    def _preconditions(self):
        """销毁前硬断言：备份完整、私钥存在且哈希与清单一致、探针可用。

        返回:
            (ok: bool, detail: dict)；不满足时调用方必须立即停止。
        """
        from s3_phase_b_recycle import RecycleProbe
        manifest = json.loads((self.backup_dir / "manifest.json")
                             .read_text(encoding="utf-8"))
        probe = RecycleProbe(self.sender).run()
        expected = {
            "ca-key.pem": "a6913dd856e360a3f43a52c65b00b2cbdb5ac470f3d7adaf7bb625b3b4110d4a",
            "client-key.pem": "23a4a549d10d74d33ba8967d357dad49a31ced0d60baccc903d1eead9a5ae8a3",
            "private_key.pem": "cdf51fefbfb140bb2dee44f6569aa23a3e0d6c34bc7ed88da195bd271efae496",
            "server-key.pem": "722a0c8683c40511148c5e36112ef23f7d07223915037278842e55cf9535d157",
        }
        hashes = {}
        for name in self.PRIVATE_NAMES:
            p = self.quarantine / name
            hashes[name] = self.sha256(p) if p.is_file() else None
        logs = {str(p): self.sha256(p) if p.is_file() else None
                for p in self.log_files}
        ok = (manifest.get("ok") is True
              and not manifest.get("private_names_in_backup")
              and not manifest.get("private_body_hits")
              and probe.get("ok") is True
              and all(hashes[n] == expected[n] for n in self.PRIVATE_NAMES)
              and all(v is not None for v in logs.values()))
        detail = {"backup_ok": manifest.get("ok"),
                  "backup_files": manifest.get("copied"),
                  "backup_private_leak": manifest.get("private_names_in_backup"),
                  "recycle_probe": probe,
                  "pre_private_hashes": hashes,
                  "pre_log_hashes": logs,
                  "ok": ok}
        self.evidence["preconditions"] = detail
        return ok, detail

    def _preserve_state(self):
        """记录 4 个证书/公钥与副本文件数，供销毁后比对。"""
        keep = {n: self.sha256(self.quarantine / n) for n in self.MUST_KEEP}
        files = [p for p in self.quarantine.rglob("*") if p.is_file()]
        return {"must_keep_hashes": keep, "quarantine_file_count": len(files),
                "quarantine_bytes": sum(p.stat().st_size for p in files)}

    def run(self):
        """执行 D3；前置不满足则不做任何销毁。

        返回:
            evidence dict，含两批回收站结果、销毁前后状态、处置后清单。
        """
        ok, pre = self._preconditions()
        if not ok:
            self.evidence["aborted"] = "precondition_failed"
            return self.evidence

        before = self._preserve_state()
        self.evidence["before"] = before

        # 批次 1：4 个私钥（<=10），逐批验证。
        private_paths = [self.quarantine / n for n in self.PRIVATE_NAMES]
        batch1 = self.sender.send(private_paths)
        self.evidence["batch1_private"] = batch1
        if not batch1["all_ok"]:
            self.evidence["aborted"] = "batch1_failed"
            return self.evidence

        # 批次 2：2 个关联日志备份（<=10），逐批验证。
        batch2 = self.sender.send(self.log_files)
        self.evidence["batch2_logs"] = batch2
        if not batch2["all_ok"]:
            self.evidence["aborted"] = "batch2_failed"
            return self.evidence

        after = self._preserve_state()
        self.evidence["after"] = after
        self.evidence["must_keep_unchanged"] = (
            before["must_keep_hashes"] == after["must_keep_hashes"])
        self.evidence["quarantine_count_delta"] = (
            after["quarantine_file_count"] - before["quarantine_file_count"])

        # 阶段 B 处置后清单：原 SHA256SUMS 不改写，另出一份过滤清单。
        sums = self.quarantine / "SHA256SUMS"
        original = sums.read_text(encoding="utf-8").splitlines()
        kept_lines, removed_lines = [], []
        for line in original:
            if line.startswith("#"):
                kept_lines.append(line)
                continue
            name = line.split(None, 1)[1].strip() if len(line.split(None, 1)) > 1 else ""
            if name in self.PRIVATE_NAMES:
                removed_lines.append(line)
            else:
                kept_lines.append(line)
        post = self.quarantine / "SHA256SUMS_PHASE_B"
        with post.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(kept_lines) + "\n")
        self.evidence["post_sums"] = {
            "path": str(post), "kept_lines": len(kept_lines),
            "removed_private_entries": len(removed_lines),
            "original_untouched": True}

        self.evidence["all_ok"] = bool(
            self.evidence["must_keep_unchanged"]
            and self.evidence["quarantine_count_delta"] == -4
            and batch1["all_ok"] and batch2["all_ok"])
        return self.evidence


class PhaseBReporter:
    """把销毁证据与后续校验结果落盘到 test/data/。"""

    def __init__(self, root):
        """参数: root: 项目根（Path）。"""
        self.out = Path(root) / "test" / "data"

    def write(self, name, payload):
        """写 JSON 证据并返回路径。"""
        p = self.out / name
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        return str(p)
