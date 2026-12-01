# -*- coding: utf-8 -*-
"""维修反馈 Schema 校验与诊断一致性检测。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

import jsonschema

from ..common.config import CONFIG
from ..common.utils import json_read, now_iso

PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
REPORT_SUFFIXES = (".pdf", ".docx", ".xlsx", ".txt", ".md")
ROOT_CAUSE_KEYWORDS = ("IGBT", "绝缘", "电缆", "过流", "过热", "击穿", "编码器", "PLC",
                       "接触器", "轴承", "传感器", "电源", "通讯", "短路", "接地")


class FeedbackValidator:
    """反馈校验与归一化；不通过则拒绝进入审核流程。"""

    def __init__(self, schema_path: Path | str | None = None) -> None:
        self.schema: Dict = json_read(schema_path or CONFIG.FEEDBACK_SCHEMA, default={}) or {}
        self.validator = jsonschema.Draft7Validator(self.schema)

    def validate(self, payload: Dict) -> Tuple[bool, List[str]]:
        errors = sorted(self.validator.iter_errors(payload or {}), key=lambda e: list(e.path))
        messages = [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors]
        for path in (payload or {}).get("photos") or []:
            if not str(path).lower().endswith(PHOTO_SUFFIXES):
                messages.append(f"照片格式不支持: {path}")
        for path in (payload or {}).get("report_files") or []:
            if not str(path).lower().endswith(REPORT_SUFFIXES):
                messages.append(f"检测报告格式不支持: {path}")
        return (not messages), messages

    def normalize(self, payload: Dict, workorder: Dict, technician: str) -> Dict:
        data = {
            "workorder_id": payload.get("workorder_id") or workorder["workorder_id"],
            "actual_fault": dict(payload.get("actual_fault") or {}),
            "repair_record": {
                "actual_steps": [str(s) for s in (payload.get("repair_record") or {})
                                 .get("actual_steps", [])],
                "actual_spares": [s for s in (payload.get("repair_record") or {})
                                  .get("actual_spares", []) if isinstance(s, dict)],
                "actual_hours": float((payload.get("repair_record") or {})
                                      .get("actual_hours", 0) or 0),
            },
            "photos": list(payload.get("photos") or []),
            "report_files": list(payload.get("report_files") or []),
            "trial_run_result": str(payload.get("trial_run_result") or ""),
            "technician_feedback": str(payload.get("technician_feedback") or ""),
            "submitted_by": technician,
            "submitted_at": now_iso(),
            "expert_review": {"status": "PENDING", "reviewer": None,
                              "comment": "", "reviewed_at": None},
        }
        mismatch, reason = self.detect_mismatch(data, workorder)
        data["diagnosis_consistency"] = {"mismatch": mismatch, "reason": reason,
                                         "checked_at": now_iso()}
        return data

    @staticmethod
    def detect_mismatch(feedback: Dict, workorder: Dict) -> Tuple[bool, str]:
        payload = workorder.get("payload") or workorder
        fc = payload.get("fault_classification") or {}
        diagnosed = " ".join(
            [str(c.get("candidate", "")) if isinstance(c, dict) else str(c)
             for c in (fc.get("root_cause") or [])])
        actual = str((feedback.get("actual_fault") or {}).get("confirmed_root_cause", ""))
        diag_kw = {kw for kw in ROOT_CAUSE_KEYWORDS if kw in diagnosed}
        actual_kw = {kw for kw in ROOT_CAUSE_KEYWORDS if kw in actual}
        if not actual_kw:
            return True, "实际根因未包含可识别的技术关键词，需专家确认"
        if diag_kw and not (diag_kw & actual_kw):
            return True, (f"诊断根因关键词 {sorted(diag_kw)} 与实际问题 "
                          f"{sorted(actual_kw)} 不一致，已标记为诊断偏差案例")
        return False, "实际根因与诊断一致"
