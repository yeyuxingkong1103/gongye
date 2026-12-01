"""备份与恢复：业务库、知识图谱镜像、Trace 与上传附件打包为 tar.gz。"""
import shutil
import tarfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from app import config, database


class BackupService:
    """备份服务：生产环境由定时任务每日执行，保留最近 7 份。"""

    @staticmethod
    def create(note: str = "") -> Dict:
        """生成备份包并返回路径与校验信息。"""
        backup_dir = Path(config.BACKUP_DIR)
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = backup_dir / f"agent_backup_{stamp}.tar.gz"
        # 先把 WAL 落盘，保证复制到的 db 文件一致
        with database.get_conn() as conn:
            conn.execute("PRAGMA wal_checkpoint(FULL)")
        with tarfile.open(target, "w:gz") as tar:
            tar.add(config.DB_PATH, arcname="agent.db")
            tar.add(config.GRAPH_FILE, arcname="graph/industrial_graph.json")
            tar.add(config.TRACE_DIR, arcname="traces")
            if Path(config.UPLOAD_DIR).exists():
                tar.add(config.UPLOAD_DIR, arcname="uploads")
            manifest = backup_dir / "MANIFEST.txt"
            manifest.write_text(f"backup={target.name}\nnote={note}\n"
                                f"created_at={datetime.now().isoformat(timespec='seconds')}\n",
                                encoding="utf-8")
            tar.add(manifest, arcname="MANIFEST.txt")
        size = target.stat().st_size
        return {"file": str(target), "size_bytes": size, "note": note,
                "created_at": datetime.now().isoformat(timespec="seconds")}

    @staticmethod
    def list() -> List[Dict]:
        """列出备份包。"""
        items = []
        for path in sorted(Path(config.BACKUP_DIR).glob("agent_backup_*.tar.gz"), reverse=True):
            items.append({"file": path.name, "size_bytes": path.stat().st_size,
                          "mtime": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")})
        return items

    @staticmethod
    def restore(filename: str) -> Dict:
        """从备份恢复：只允许备份目录内的文件名，防止路径穿越。"""
        name = Path(filename).name
        source = Path(config.BACKUP_DIR) / name
        if not name.startswith("agent_backup_") or not source.exists():
            return {"status": "FAILED", "reason": "备份文件不存在或名称非法"}
        temp = Path(config.BACKUP_DIR) / "restore_tmp"
        if temp.exists():
            shutil.rmtree(temp)
        temp.mkdir(parents=True)
        with tarfile.open(source, "r:gz") as tar:
            tar.extractall(temp)
        restored_db = temp / "agent.db"
        if not restored_db.exists():
            return {"status": "FAILED", "reason": "备份包缺少 agent.db"}
        shutil.copy2(restored_db, config.DB_PATH)
        database.init_db()
        counts = database.table_counts()
        return {"status": "OK", "restored_from": name, "counts": counts}
