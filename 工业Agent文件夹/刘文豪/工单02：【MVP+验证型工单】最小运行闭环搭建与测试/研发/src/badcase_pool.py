"""工单02 —— Badcase 抓包池。

白盒调试台每次「一键标记」都会把 Query、召回 Chunk、模型回复与缺陷
类型追加写入 badcases_pool.jsonl，供工单03 做修复前后对比。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 三类缺陷类型（与工单02 PDF 对齐）
DEFECT_TYPES = ["CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION"]


class BadcasePool:
    """基于 JSONL 的 Badcase 持久化仓库。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        default_dir = ROOT / "outputs" / "工单02"
        default_dir.mkdir(parents=True, exist_ok=True)
        self.path = Path(path or default_dir / "badcases_pool.jsonl")

    def append(self, query: str, chunks: List[Dict], answer: str, defect_type: str,
               note: str = "") -> Dict:
        """追加一条 Badcase，返回落库记录。"""
        if defect_type not in DEFECT_TYPES:
            raise ValueError(f"非法缺陷类型: {defect_type}，应为 {DEFECT_TYPES}")
        record = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "query": query,
            "defect_type": defect_type,
            "note": note,
            "answer": answer,
            "chunks": chunks,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def load_all(self) -> List[Dict]:
        """读取全部 Badcase。"""
        if not self.path.exists():
            return []
        records = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))
        return records

    def stats(self) -> Dict[str, int]:
        """按缺陷类型统计数量。"""
        counts = {t: 0 for t in DEFECT_TYPES}
        for rec in self.load_all():
            counts[rec["defect_type"]] = counts.get(rec["defect_type"], 0) + 1
        return counts
