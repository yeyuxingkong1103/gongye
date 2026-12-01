# -*- coding: utf-8 -*-
"""数据清洗：Pandas + 正则处理空值、异常字符、重复行，并保留前后对照。"""
import re
from typing import Dict, List

import pandas as pd

from ..utils import clean_cell, normalize_text


class DataCleaner:
    """统一清洗器，所有抽取器共用，保证“清洗前后可对照”。"""

    def __init__(self) -> None:
        self.logs: List[Dict] = []

    def clean_rows(self, rows: List[List[str]], dataset: str, header: bool = True) -> List[List[str]]:
        """清洗二维表格：去空行、去重、单元格归一化。"""
        before = len(rows)
        cleaned: List[List[str]] = []
        seen = set()
        for row in rows:
            cells = [clean_cell(c) for c in row]
            if not any(cells):
                continue
            key = tuple(cells)
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(cells)
        self.logs.append({
            "dataset": dataset, "stage": "table",
            "before_rows": before, "after_rows": len(cleaned),
            "dropped_empty": before - len(cleaned),
        })
        return cleaned

    def clean_items(self, items: List[Dict], dataset: str) -> List[Dict]:
        """清洗知识条目：空值统一为 None、字符串去噪、按标题去重。"""
        before = len(items)
        seen, output = set(), []
        for item in items:
            fields = {}
            for key, value in item.get("fields", {}).items():
                if isinstance(value, str):
                    value = normalize_text(re.sub(r"[*`#>]", "", value))
                    if value in {"", "-", "—", "无", "N/A", "null"}:
                        value = None
                fields[key] = value
            item["fields"] = fields
            dedupe_key = (item["item_type"], item.get("title", ""), item.get("source_anchor", ""))
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            output.append(item)
        self.logs.append({
            "dataset": dataset, "stage": "items",
            "before_rows": before, "after_rows": len(output),
            "dropped_empty": before - len(output),
        })
        return output

    def save_report(self, path) -> None:
        """把清洗前后对照写入 CSV。"""
        pd.DataFrame(self.logs).to_csv(path, index=False, encoding="utf-8-sig")
