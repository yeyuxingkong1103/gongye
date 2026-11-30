"""工单8（04）—— 运维能力：审计日志脱敏 / Webhook 幂等 / 备份恢复。

- AuditLogger：记录谁、何时、调用了什么、结果；对密钥/令牌脱敏。
- WebhookHandler：EAM 状态变更回调，按 event_id 幂等去重。
- BackupManager：数据备份/恢复（tar），供故障恢复。
"""

from __future__ import annotations

import json
import re
import tarfile
import time
from pathlib import Path
from typing import Dict, List, Optional

# 敏感字段/模式（脱敏）
SENSITIVE_KEYS = {"password", "token", "api_key", "secret", "authorization", "cookie"}
SECRET_PATTERN = re.compile(r"(sk-[A-Za-z0-9]{8,}|Bearer\s+[A-Za-z0-9._-]+)")


class AuditLogger:
    """审计日志（脱敏后留存）。"""

    def __init__(self) -> None:
        self.logs: List[Dict] = []

    @staticmethod
    def _mask(value: str) -> str:
        """对密钥类字符串做掩码。"""
        if not isinstance(value, str) or len(value) <= 4:
            return "****"
        return value[:2] + "****" + value[-2:]

    def _redact(self, data: dict) -> dict:
        """递归脱敏：命中敏感键或密钥模式。"""
        out = {}
        for k, v in data.items():
            if k.lower() in SENSITIVE_KEYS and isinstance(v, str):
                out[k] = self._mask(v)
            elif isinstance(v, dict):
                out[k] = self._redact(v)
            elif isinstance(v, str):
                out[k] = SECRET_PATTERN.sub("****", v)
            else:
                out[k] = v
        return out

    def log(self, actor: str, action: str, target: str, result: str,
            payload: Optional[dict] = None) -> Dict:
        """写一条审计日志（脱敏）。"""
        entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "actor": actor, "action": action, "target": target, "result": result,
            "payload": self._redact(payload or {}),
        }
        self.logs.append(entry)
        return entry


class WebhookHandler:
    """EAM 状态变更 Webhook（幂等去重）。"""

    def __init__(self) -> None:
        self.processed: Dict[str, Dict] = {}
        self.duplicates = 0

    def handle(self, event: Dict) -> Dict:
        """处理事件；event_id 重复则直接返回，避免重复消费。"""
        event_id = event.get("event_id")
        if not event_id:
            return {"error": "MISSING_EVENT_ID"}
        if event_id in self.processed:
            self.duplicates += 1
            return {"duplicate": True, "event_id": event_id}
        self.processed[event_id] = event
        return {"duplicate": False, "event_id": event_id,
                "workorder_id": event.get("workorder_id"),
                "new_status": event.get("status")}


class BackupManager:
    """数据备份/恢复（tar 归档）。"""

    def __init__(self, backup_dir: Path | str) -> None:
        self.backup_dir = Path(backup_dir)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def backup(self, sources: List[Path | str], name: Optional[str] = None) -> Path:
        """打包源目录/文件到 tar.gz。"""
        name = name or f"backup_{time.strftime('%Y%m%d_%H%M%S')}.tar.gz"
        archive = self.backup_dir / name
        with tarfile.open(archive, "w:gz") as tar:
            for src in sources:
                p = Path(src)
                if p.exists():
                    tar.add(p, arcname=p.name)
        return archive

    def restore(self, archive: Path | str, dest: Path | str) -> int:
        """解包恢复，返回恢复的条目数。"""
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            tar.extractall(dest)
        return len(members)

    def list_backups(self) -> List[str]:
        return sorted(p.name for p in self.backup_dir.glob("*.tar.gz"))
