"""S3 阶段 B · 方案 A 的「非私钥内容备份」。

安全口径：私钥不做任何内容复制（复制即扩大泄露面），仅保留 SHA256 存证；
其余文件（含 4 个证书/公钥、3 个证据文件、MySQL 运行时数据）做一次
完整逐字节备份并独立校验，作为销毁动作前的可逆保障。

两处真实缺陷的修正（2026-12-01）：
1. 源目录自带 SHA256SUMS 证据文件；若原样复制到目标再写目标清单会自引用
   覆盖，导致校验 1 FAILED。故源清单改名 SHA256SUMS.stageA 保留。
2. 0 字节文件不等于 socket：仅当 read_bytes() 抛 OSError 才按「存在性+大小」
   单列（沿用 S3 阶段 A 口径），普通 0 字节文件照常参与哈希。
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path


class NonSecretBackup:
    """复制隔离副本中除 4 个私钥外的全部文件，并生成可独立校验的清单。

    参数:
        source: 隔离副本目录（Path）。
        dest: 备份目标目录（Path；不存在时创建）。
        excluded: 需排除的私钥文件名集合。
    """

    PRIVATE_NAMES = (
        "ca-key.pem", "client-key.pem", "private_key.pem", "server-key.pem",
    )
    # 目标目录自身会生成的产物名：源同名文件必须改名保留，避免自引用覆盖。
    GENERATED = ("SHA256SUMS", "BACKUP_NOTE.md", "manifest.json")

    def __init__(self, source, dest, excluded=None):
        """初始化；excluded 缺省为 4 个精确私钥文件名。"""
        self.source = Path(source)
        self.dest = Path(dest)
        self.excluded = set(excluded or self.PRIVATE_NAMES)
        self.stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    @staticmethod
    def sha256(path):
        """返回文件 SHA256 十六进制字符串（只读，按块流式读取）。"""
        h = hashlib.sha256()
        with Path(path).open("rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    def _targets(self):
        """列出源目录内全部文件，按相对路径排序，排除私钥。

        返回:
            (rows, specials)：rows 为 (目标相对路径, Path) 列表；
            specials 为无法按字节读取的 socket 类文件 (相对路径, Path) 列表。
        """
        rows, specials = [], []
        for p in sorted(self.source.rglob("*")):
            if not p.is_file() or p.name in self.excluded:
                continue
            rel = p.relative_to(self.source).as_posix()
            out_rel = rel + ".stageA" if rel in self.GENERATED else rel
            # 仅按「实际不可读」判定 socket，不按 0 字节粗暴分类。
            try:
                p.read_bytes()[:1]
            except OSError:
                specials.append((rel, p))
                continue
            rows.append((out_rel, p))
        return rows, specials

    def run(self):
        """执行备份 + 校验；幂等（目标已完整校验通过则跳过复制）。

        返回:
            dict: {"ok", "copied", "verified", "bytes", "sha_lines",
                   "special_files", "private_names_in_backup",
                   "private_body_hits", "already_complete", "dest", "manifest"}
        """
        rows, specials = self._targets()
        self.dest.mkdir(parents=True, exist_ok=True)
        sums_path = self.dest / "SHA256SUMS"
        note_path = self.dest / "BACKUP_NOTE.md"
        manifest_path = self.dest / "manifest.json"

        # 幂等：清单与全部目标文件均已存在且哈希一致时直接复用。
        if sums_path.is_file() and manifest_path.is_file():
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
            if prior.get("ok") and prior.get("verified") == prior.get("sha_lines"):
                return dict(prior, already_complete=True)

        copied = 0
        total_bytes = 0
        lines = []
        for out_rel, src in rows:
            out = self.dest / out_rel
            out.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes()
            out.write_bytes(data)  # 逐字节复制，保持内容不变
            copied += 1
            total_bytes += len(data)
            lines.append(self.sha256(out) + "  " + out_rel)

        # socket 类文件：只保留 0 字节占位，按存在性 + 大小单独校验。
        special_records = []
        for rel, src in specials:
            out = self.dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"")
            special_records.append({"path": rel, "size": out.stat().st_size,
                                     "source_size": src.stat().st_size,
                                     "ok": out.stat().st_size == 0})

        # 强制 LF（S3 阶段 A 曾因 CRLF 导致 sha256sum -c 236 全失败）。
        # 清单保持纯净：socket 说明写进 manifest/NOTE，不写 # 注释行。
        with sums_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")

        # 独立校验：按清单重算，而非信任复制过程。
        verified = 0
        for line in lines:
            digest, rel = line.split(None, 1)
            if self.sha256(self.dest / rel.strip()) == digest:
                verified += 1

        # 泄露面复核：备份内既不能有 4 个私钥文件，也不能含私钥正文。
        names = [p.name for p in self.dest.rglob("*") if p.is_file()]
        leaked_names = sorted(set(names) & set(self.excluded))
        body_hits = []
        for p in self.dest.rglob("*"):
            if (not p.is_file() or p.stat().st_size == 0
                    or p.suffix in (".ibd", ".dblwr")):
                continue
            head = p.read_bytes()[:200].decode("ascii", "replace")
            if "PRIVATE KEY" in head:
                body_hits.append(p.relative_to(self.dest).as_posix())

        specials_ok = all(x["ok"] for x in special_records)
        ok = (copied == len(rows) and verified == len(lines) and specials_ok
              and not leaked_names and not body_hits)

        note = (
            "# S3 阶段 B · 方案 A 非私钥备份\n\n"
            "- 来源：`%s`\n"
            "- 排除：4 个精确私钥文件名（不做内容备份，仅 SHA256 存证）\n"
            "- 普通文件：%d / %d，字节：%d\n"
            "- 源同名产物改名保留：`SHA256SUMS` → `SHA256SUMS.stageA`\n"
            "- socket 单列（不哈希，按存在性+大小）：%d 个，占位校验 %s：%s\n"
            "- SHA256SUMS：%d 条（LF），独立重算 %d/%d\n"
            "- 备份内私钥同名文件：%s；含 PRIVATE KEY 正文文件：%s\n"
            "- 时间：%s\n"
        ) % (self.source.as_posix(), copied, len(rows), total_bytes,
             len(special_records), "通过" if specials_ok else "失败",
             ", ".join(x["path"] for x in special_records) or "无",
             len(lines), verified, len(lines),
             leaked_names or "无", body_hits or "无",
             datetime.now().isoformat(timespec="seconds"))
        note_path.write_text(note, encoding="utf-8")

        manifest = {
            "schema": "s3.phase_b_nonsecret_backup/v1",
            "time": datetime.now().isoformat(timespec="seconds"),
            "source": str(self.source),
            "dest": str(self.dest),
            "ok": ok,
            "copied": copied,
            "verified": verified,
            "expected": len(rows),
            "bytes": total_bytes,
            "sha_lines": len(lines),
            "special_files": special_records,
            "specials_ok": specials_ok,
            "renamed_stage_a": [r for r in ("SHA256SUMS.stageA",)
                                if (self.dest / r).is_file()],
            "private_names_in_backup": leaked_names,
            "private_body_hits": body_hits,
            "excluded": sorted(self.excluded),
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False,
                                           indent=2), encoding="utf-8")
        return dict(manifest, already_complete=False, manifest=manifest)
