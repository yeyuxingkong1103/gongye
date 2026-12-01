# -*- coding: utf-8 -*-
"""Badcase 留痕工具。

统一把"Query + Top-3 召回片段 + 模型回复 + 缺陷类型"追加写入
badcases_pool.jsonl，供工单03做修复前后对比。
"""
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .config import Config

DEFECT_TYPES = {
    "CODE_DRIFT": "故障码语义漂移",
    "CHUNK_BROKEN": "表格/安全框被切碎",
    "NO_ACTION": "缺乏动态动作",
}


class BadcaseLogger:
    """线程安全的 jsonl 追加记录器。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or Config.BADCASE_POOL)
        self._lock = threading.Lock()

    def append(
        self,
        query: str,
        chunks: List[Dict],
        answer: str,
        defect_type: str,
        source: str = "manual",
        extra: Optional[Dict] = None,
        dedup: bool = True,
    ) -> bool:
        """追加一条 Badcase；同 Query + 缺陷类型默认去重。"""
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "source": source,
            "query": query,
            "defect_type": defect_type,
            "defect_name": DEFECT_TYPES.get(defect_type, defect_type),
            "retrieved_chunks": chunks,
            "answer": answer,
        }
        if extra:
            record.update(extra)
        with self._lock:
            if dedup and self._exists(query, defect_type):
                return False
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True

    def _exists(self, query: str, defect_type: str) -> bool:
        if not self.path.exists():
            return False
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("query") == query and rec.get("defect_type") == defect_type:
                    return True
        return False

    def load_all(self) -> List[Dict]:
        if not self.path.exists():
            return []
        out: List[Dict] = []
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        continue
        return out

    def clear(self) -> None:
        if self.path.exists():
            self.path.write_text("", encoding="utf-8")
