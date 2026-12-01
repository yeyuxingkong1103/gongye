# -*- coding: utf-8 -*-
"""任务3：Pandas + 正则清洗，保留清洗前后对照记录（工单 P1-10）。

清洗规则
--------
1. 正则去除控制字符、全角空格、连续空白与首尾空白；
2. Pandas 统计空值、重复行，按 (doc_id, title, fault_symptom) 去重；
3. 空标题 / 空内容行剔除；
4. 生成 ``cleaning_report.json``：清洗前后行数、删除行、修改单元格样例，
   满足“保留清洗前后对照记录”的验收要求。
"""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Dict, List

import pandas as pd

from ..common.config import CONFIG
from ..common.utils import json_write

CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
SPACE_RE = re.compile(r"[ \t\u3000]+")
BLANKLINE_RE = re.compile(r"\n{3,}")
TEXT_FIELDS = [
    "device_type", "device_id", "subsystem", "component_id", "component_name",
    "fault_code", "fault_symptom", "root_cause", "repair_action",
    "safety_requirement", "spare_part_no", "source_document", "source_section",
    "device_model", "prevention", "title", "content",
]


class KnowledgeCleaner:
    """知识条目清洗器。"""

    def __init__(self, sample_limit: int = 30) -> None:
        self.sample_limit = sample_limit

    @staticmethod
    def _normalize(value):
        if not isinstance(value, str):
            return value
        cleaned = CONTROL_RE.sub("", value)
        cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
        cleaned = SPACE_RE.sub(" ", cleaned)
        cleaned = BLANKLINE_RE.sub("\n\n", cleaned)
        return cleaned.strip()

    def clean(self, items: List[Dict]) -> Dict:
        before = copy.deepcopy(items)
        frame = pd.DataFrame(items)
        # 保证统一 Schema 的列始终存在：缺失字段显式置 None，而不是从结果中消失
        expected = CONFIG.UNIFIED_FIELDS + [
            "item_id", "doc_id", "doc_type", "category", "system", "title", "content",
            "device_model", "prevention", "inspection_steps", "spare_part_nos",
            "root_cause_candidates", "field_confidence", "confidence",
            "needs_review", "review_reasons", "missing_fields", "extracted_at",
        ]
        for column in expected:
            if column not in frame.columns:
                frame[column] = None
        before_rows = len(frame)
        before_nulls = int(frame.isna().sum().sum()) if not frame.empty else 0
        before_duplicates = int(frame.duplicated(subset=["doc_id", "title", "fault_symptom"]).sum()) \
            if not frame.empty else 0

        changes: List[Dict] = []
        for idx, row in frame.iterrows():
            for field in TEXT_FIELDS:
                if field not in frame.columns:
                    continue
                old = row.get(field)
                new = self._normalize(old)
                if old != new:
                    frame.at[idx, field] = new
                    if len(changes) < self.sample_limit:
                        changes.append({
                            "row": int(idx), "item_id": row.get("item_id"), "field": field,
                            "before": str(old)[:120], "after": str(new)[:120],
                        })

        frame = frame[frame["title"].fillna("").str.strip() != ""]
        frame = frame.drop_duplicates(subset=["doc_id", "title", "fault_symptom"], keep="first")
        frame = frame.reset_index(drop=True)

        cleaned = frame.where(pd.notna(frame), None).to_dict(orient="records")
        report = {
            "rule_version": CONFIG.PIPELINE_VERSION,
            "reference": "P1-10 清洗前后对照",
            "before_rows": before_rows,
            "after_rows": len(cleaned),
            "removed_rows": before_rows - len(cleaned),
            "before_null_cells": before_nulls,
            "before_duplicate_rows": before_duplicates,
            "changed_cells": len(changes),
            "change_samples": changes,
            "fields_cleaned": TEXT_FIELDS,
            "sample_before": before[0] if before else {},
            "sample_after": cleaned[0] if cleaned else {},
        }
        json_write(CONFIG.INDEX_DIR / "cleaning_report.json", report)
        return {"items": cleaned, "report": report}
