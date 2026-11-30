"""工单01 —— 数据资产盘点。

统计知识库 8 大目录的文档数、格式、大小与业务分类，产出可追溯的
资产清单（含 doc_id），为后续解析/切块/图谱提供输入基线。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.loader import KbLoader   # noqa: E402


class DataInventory:
    """知识库资产盘点器。"""

    def __init__(self) -> None:
        self.loader = KbLoader()

    def rows(self) -> List[dict]:
        """逐文件资产行。"""
        return self.loader.inventory()

    def by_category(self) -> Dict[str, dict]:
        """按业务分类聚合：文件数、总字节、格式集合。"""
        agg: Dict[str, dict] = {}
        for row in self.rows():
            cat = row["category"]
            item = agg.setdefault(cat, {"files": 0, "bytes": 0, "formats": set()})
            item["files"] += 1
            item["bytes"] += row["size_bytes"]
            item["formats"].add(row["format"])
        # set 转 list 便于序列化
        for item in agg.values():
            item["formats"] = sorted(item["formats"])
        return agg

    def summary(self) -> dict:
        """总览：目录数、文件数、总大小、分类明细。"""
        rows = self.rows()
        return {
            "category_count": len(self.by_category()),
            "file_count": len(rows),
            "total_bytes": sum(r["size_bytes"] for r in rows),
            "total_kb": round(sum(r["size_bytes"] for r in rows) / 1024, 1),
            "categories": self.by_category(),
            "assets": rows,
        }

    def counts_for_chart(self) -> Dict[str, int]:
        """供柱状图使用的「分类 → 文件数」。"""
        return {cat: info["files"] for cat, info in self.by_category().items()}

    def write(self, path: Path) -> dict:
        """写出资产清单 JSON。"""
        summary = self.summary()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        return summary


if __name__ == "__main__":
    inv = DataInventory()
    s = inv.write(ROOT / "outputs" / "工单01" / "data_inventory.json")
    print("目录数:", s["category_count"], "文件数:", s["file_count"], "总KB:", s["total_kb"])
    for cat, info in s["categories"].items():
        print(f"  {cat}: {info['files']} 份, {info['bytes']} 字节, 格式={info['formats']}")
