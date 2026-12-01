#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3 阶段 A 证据产物生成器（与隔离执行器解耦，保持单文件 ≤300 行）。

职责: 把 DbDataQuarantine 的实测结果写成 SHA256SUMS、RUNTIME_ASSETS.md、
      ROLLBACK.md、LATEST 指针与可入库的 JSON 证据。
边界: 只新增文件，不删除、不压缩、不改写历史 manifest.json / 既有证据。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


class ArtifactWriter:
    """阶段 A 证据产物写入器。

    参数:
        root: 项目根目录 Path。
        target: 隔离副本目录 Path（已被 .gitignore 忽略）。
        source: 原 db_data 路径 Path，用于判定 source_absent。
        evidence: JSON 证据路径 Path（放 test/data，确保可入版本库）。
    """

    POINTER = "DB_DATA_QUARANTINE_LATEST"   # 与 B4 的 webapp/LATEST 互不干扰
    PRIVATE_KEYS = ("ca-key.pem", "server-key.pem", "client-key.pem", "private_key.pem")

    def __init__(self, root: Path, target: Path, source: Path, evidence: Path):
        self.root = root
        self.target = target
        self.source = source
        self.evidence = evidence

    @staticmethod
    def _sha256(path: Path) -> str:
        """计算小文件（清单自身）的 SHA256，分块读取避免内存峰值。"""
        import hashlib
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def write_sums(self, rows: list) -> Path:
        """写 sha256sum -c 兼容清单；socket 等特殊文件以注释单列，避免校验报错。

        参数: rows: 移动前采集的清单（含 kind=file/special）。
        返回: SHA256SUMS 路径。
        """
        lines = []
        special = [r for r in rows if r["kind"] == "special"]
        if special:
            lines.append("# SPECIAL (unix socket / 0 byte / 无法按字节读取，Windows 实测):")
            for r in special:
                lines.append("#   %s  size=%d" % (r["rel"], r["size"]))
        lines += ["%s  %s" % (r["sha256"], r["rel"])
                  for r in rows if r["kind"] == "file"]
        p = self.target / "SHA256SUMS"
        # 强制 LF：Git Bash 的 sha256sum -c 会把 CRLF 的 \r 当作文件名的一部分，
        # 导致全部条目 FAILED（本轮实测发现并修正）。
        with p.open("w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        return p

    def normalize_sums(self) -> dict:
        """把既有 SHA256SUMS 规范为 LF，并同步 JSON 证据里的清单摘要。

        用途: 修正 Windows 首次生成误用 CRLF 导致 `sha256sum -c` 全失败的问题；
              可重复执行（已是 LF 时只重算摘要，不改动清单内容）。
        返回: {"changed": bool, "sha256sums_sha256": str, "lines": int}。
        """
        p = self.target / "SHA256SUMS"
        raw = p.read_bytes().decode("utf-8")
        changed = "\r\n" in raw
        lines = raw.replace("\r\n", "\n").splitlines()
        if changed:
            with p.open("w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines) + "\n")
        digest = self._sha256(p)
        if self.evidence.is_file():
            ev = json.loads(self.evidence.read_text(encoding="utf-8"))
            ev["sha256sums_sha256"] = digest
            ev["sha256sums_newline"] = "LF"
            self.evidence.write_text(
                json.dumps(ev, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"changed": changed, "sha256sums_sha256": digest,
                "lines": len(lines)}

    def write_ledger(self, info: dict, verify: dict) -> Path:
        """写运行时资产台账：分类、私钥清单、校验结论、回滚与阶段 B 待确认项。"""
        lines = [
            "# 运行时资产台账（RUNTIME_ASSETS）",
            "",
            "> 生成时间：%s（阶段 A 隔离执行时自动生成）"
            % datetime.now().isoformat(timespec="seconds"),
            "> 本台账记录**当前**运行时资产状态；`design/manifest.json` 是 tag "
            "`v0.1-03-1`",
            "> 时点的历史快照，按「历史不重写」原则保持原样，不代表当前文件树。",
            "",
            "## 一、阶段 A 隔离结果",
            "",
            "| 项 | 值 |",
            "|---|---|",
            "| 原路径 | `deploy/db_data/`（已不存在） |",
            "| 隔离副本 | `deploy/backups/%s/` |" % self.target.name,
            "| 文件数 / 字节 | %d / %d（%.2f MB） |" % (
                info["file_count"], info["total_bytes"],
                info["total_bytes"] / 1048576),
            "| 删除文件数 | **0**（纯移动，可逆） |",
            "| 压缩 / 打包 | 无（未打 tar） |",
            "| 校验 | %d/%d 文件复核通过（含 %d 个 socket 按存在性+大小），all_ok=%s |" % (
                verify["matched"], verify["checked"],
                len(info["special_files"]), verify["all_ok"]),
            "| 清单 | `SHA256SUMS`（`sha256sum -c SHA256SUMS` 可复核） |",
            "| 回滚 | `mv deploy/backups/%s deploy/db_data` |" % self.target.name,
            "",
            "## 二、资产分类（按顶层目录）",
            "",
            "| 顶层 | 文件数 | 字节 | 可重建性 |",
            "|---|---:|---:|---|",
        ]
        rebuild = {"#innodb_redo": "可重建（redo log）",
                   "#innodb_temp": "可重建（临时表空间）",
                   "mysql": "可重建（系统库）", "sys": "可重建（系统库）",
                   "performance_schema": "可重建（系统库）",
                   "<root>": "可重建（系统表空间/binlog/证书）",
                   "scadalts": "**不可重建：唯一含业务数据的资产**"}
        for k, v in sorted(info["top_dirs"].items(), key=lambda x: -x[1]["bytes"]):
            lines.append("| `%s` | %d | %d | %s |" % (
                k, v["files"], v["bytes"], rebuild.get(k, "未分类")))
        lines += ["", "## 三、私钥与证书（阶段 A 随整体隔离，未销毁）", "",
                  "| 文件 | 类型 |", "|---|---|"]
        for p in info["pem_files"]:
            kind = "**私钥**" if Path(p).name in self.PRIVATE_KEYS else "公钥/证书"
            lines.append("| `%s` | %s |" % (p, kind))
        lines += [
            "",
            "> 这些是 MySQL 8 初始化自动生成的自签证书，不是人工签发的生产凭据；",
            "> 但仍是明文私钥，**不得入库、不得随项目打包外发**"
            "（`deploy/backups/` 已 gitignore）。",
            "> 阶段 A 零删除，私钥完整留在隔离副本内；"
            "**销毁动作留到阶段 B 二次确认后执行**。",
            "",
            "## 四、阶段 B 待确认（本轮未执行）",
            "",
            "- D3：4 个私钥建议从隔离副本单独销毁（MySQL 重建会自动生成新的一套）；",
            "- D4：保留期建议 30 天，到期后才压缩或销毁整个隔离副本；",
            "- D5：`tar.gz` 冷备包本轮未打——打包会再复制一份私钥，扩大泄露面，",
            "  与「私钥不留存」冲突，故等用户单独确认后再决定；",
            "- 执行阶段 B 前会再次逐项列出受影响文件、给出校验结果并要求单独确认。",
            "",
            "## 五、影响范围（实测）",
            "",
            "- 工单01–06 源码、报告、`test/data/`、Web 应用 `seed.json` 均不依赖该目录；",
            "- 线上应用 `industrial-fault-agent` 不使用 MySQL，本次隔离不影响线上服务；",
            "- `deploy/docker-compose.yml` 仍挂载 `./db_data:/var/lib/mysql`，",
            "  下次 `docker compose up` 会按 `MYSQL_DATABASE=scadalts` 重建空库（属预期）。",
        ]
        p = self.target / "RUNTIME_ASSETS.md"
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p

    def write_rollback(self) -> Path:
        """写回滚说明（只描述命令，不执行）。"""
        lines = [
            "# 阶段 A 回滚说明",
            "",
            "本隔离为纯移动、零删除，回滚只需一次反向 `mv`：",
            "",
            "```bash",
            'cd "<项目根>"',
            'mv "deploy/backups/%s" "deploy/db_data"' % self.target.name,
            "```",
            "",
            "回滚后可用 `cd deploy/backups/%s && sha256sum -c SHA256SUMS`"
            % self.target.name,
            "复核文件完整性；回滚会恢复原 MySQL 物理数据目录（含 scadalts 业务数据）。",
            "",
            "注意：回滚前请确认 `mysql` 等容器处于停止状态，避免文件句柄占用。",
        ]
        p = self.target / "ROLLBACK.md"
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p

    def write_pointer(self) -> Path:
        """写隔离副本指针，供幂等重跑与阶段 B 定位（不覆盖 B4 的 webapp/LATEST）。"""
        p = self.root / "deploy" / "backups" / self.POINTER
        p.write_text(self.target.name + "\n", encoding="utf-8")
        return p

    def write_evidence(self, info: dict, verify: dict, sums: Path,
                       docker: str) -> Path:
        """写可入库 JSON 证据（test/data，避开被忽略的 backups 目录）。"""
        data = {
            "schema": "s3.db_data_quarantine/v1",
            "phase": "A",
            "time": datetime.now().isoformat(timespec="seconds"),
            "source": "deploy/db_data",
            "target": self.target.relative_to(self.root).as_posix(),
            "source_absent": not self.source.exists(),
            "deleted_files": 0,
            "compressed": False,
            "docker_mysql_state": docker,
            "file_count": info["file_count"],
            "total_bytes": info["total_bytes"],
            "top_dirs": info["top_dirs"],
            "pem_files": info["pem_files"],
            "private_keys": info["private_keys"],
            "special_files": info["special_files"],
            "sha256sums_file": sums.relative_to(self.root).as_posix(),
            "sha256sums_sha256": self._sha256(sums),
            "verification": verify,
            "rollback": "mv deploy/backups/%s deploy/db_data" % self.target.name,
            "decisions": {
                "D1": "confirmed: 用户确认执行阶段 A",
                "D2": "deploy/backups/db_data_<时间戳>/",
                "D3": "阶段 A 零删除，私钥随整体隔离保留；销毁待阶段 B 二次确认",
                "D4": "保留期建议 30 天，阶段 B 另行确认",
                "D5": "本轮未打 tar（避免私钥二次扩散），待用户单独确认",
            },
            "manifest_json": "design/manifest.json 为 v0.1-03-1 历史快照，未改写",
        }
        self.evidence.parent.mkdir(parents=True, exist_ok=True)
        self.evidence.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return self.evidence

    def write_all(self, info: dict, verify: dict, docker: str) -> dict:
        """按依赖顺序写全部产物并返回相对路径 dict。

        参数: info: 预检盘点 dict；verify: 移动后校验 dict；docker: 容器状态字符串。
        返回: 各产物相对项目根的路径 dict。
        """
        sums = self.write_sums(info["rows"])
        ledger = self.write_ledger(info, verify)
        rollback = self.write_rollback()
        pointer = self.write_pointer()
        evidence = self.write_evidence(info, verify, sums, docker)
        return {k: p.relative_to(self.root).as_posix() for k, p in (
            ("SHA256SUMS", sums), ("RUNTIME_ASSETS", ledger),
            ("ROLLBACK", rollback), ("POINTER", pointer),
            ("JSON_EVIDENCE", evidence))}
