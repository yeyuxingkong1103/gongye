# -*- coding: utf-8 -*-
"""维修工单 -> 标准故障案例（知识蒸馏）。

只搬运已审核的现场事实：现象、实际根因、实际步骤、更换备件、试运行结果、
证据来源。不修改专家结论，不补造证据。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import jsonschema

from ..common.config import CONFIG
from ..common.utils import json_read, now_iso, sha1_text


class CaseDistiller:
    """案例蒸馏与完整性/证据校验。"""

    REQUIRED_FIELDS = ("case_id", "workorder_id", "device_id", "fault_code",
                       "phenomenon", "confirmed_root_cause", "measures", "evidence")

    def __init__(self) -> None:
        self.schema: Dict = json_read(CONFIG.KNOWLEDGE_SCHEMA, default={}) or {}
        self.validator = jsonschema.Draft7Validator(self.schema)

    def build(self, workorder: Dict, feedback: Dict, version: str,
              commit_sha: str = "no-git") -> Dict:
        payload = workorder.get("payload") or workorder
        fc = payload.get("fault_classification") or {}
        actual = feedback.get("actual_fault") or {}
        record = feedback.get("repair_record") or {}
        spares = []
        for spare in record.get("actual_spares") or []:
            if not isinstance(spare, dict):
                continue
            spares.append({"part_no": spare.get("part_no", ""),
                           "part_name": spare.get("part_name") or spare.get("name", ""),
                           "quantity": int(spare.get("quantity", 1) or 1)})
        evidence: List[Dict] = []
        for item in payload.get("evidence_sources") or []:
            if isinstance(item, dict):
                evidence.append({**item, "type": "diagnosis_evidence"})
        evidence.append({"source": "workorder_feedback", "type": "field_feedback",
                         "workorder_id": payload.get("workorder_id"),
                         "submitted_by": feedback.get("submitted_by"),
                         "submitted_at": feedback.get("submitted_at")})
        for path in feedback.get("photos") or []:
            evidence.append({"source": path, "type": "field_photo"})
        for path in feedback.get("report_files") or []:
            evidence.append({"source": path, "type": "inspection_report"})
        fault_code = fc.get("fault_code") or "UNKNOWN"
        fault_type = actual.get("fault_type") or fc.get("fault_type") or "设备异常"
        observed = feedback.get("technician_feedback") or ""
        phenomenon = (f"{fc.get('device_name') or fc.get('device_id')} 出现 {fault_type}"
                      f"（{fault_code}）；现场反馈：{observed[:120]}")
        prevention = self._prevention(spares, fault_code)
        return {
            "case_id": f"KC-{sha1_text(payload.get('workorder_id', '') + fault_code)[:12].upper()}",
            "workorder_id": payload.get("workorder_id"),
            "device_id": fc.get("device_id"),
            "fault_code": fault_code,
            "fault_type": fault_type,
            "phenomenon": phenomenon,
            "confirmed_root_cause": actual.get("confirmed_root_cause", ""),
            "measures": [str(s) for s in record.get("actual_steps") or []],
            "replaced_spares": spares,
            "prevention": prevention,
            "evidence": evidence,
            "actual_hours": float(record.get("actual_hours") or 0),
            "trial_run_result": feedback.get("trial_run_result", ""),
            "reviewer": (feedback.get("expert_review") or {}).get("reviewer"),
            "diagnosis_mismatch": (feedback.get("diagnosis_consistency") or {}).get("mismatch"),
            "version": version,
            "commit_sha": commit_sha,
            "created_at": now_iso(),
        }

    @staticmethod
    def _prevention(spares: List[Dict], fault_code: str) -> str:
        parts = [s.get("part_no") for s in spares if s.get("part_no")]
        if parts:
            return (f"更换 {'、'.join(parts)} 后执行空载+带载试运行并记录温升；"
                    f"将该备件纳入季度点检与红外测温范围，避免 {fault_code} 复发")
        return (f"维修后执行 15 分钟带载试运行并记录关键测点；"
                f"将 {fault_code} 加入月度点检清单跟踪")

    def completeness(self, case: Dict) -> Tuple[bool, List[str]]:
        missing = [field for field in self.REQUIRED_FIELDS
                   if case.get(field) in (None, "", [], {})]
        if len(case.get("measures") or []) < 2:
            missing.append("measures(<2 条)")
        if not case.get("evidence"):
            missing.append("evidence(空)")
        if len(str(case.get("confirmed_root_cause", ""))) < 6:
            missing.append("confirmed_root_cause(<6 字)")
        if len(str(case.get("prevention", ""))) < 4:
            missing.append("prevention(<4 字)")
        return (not missing), missing

    def validate(self, case: Dict) -> Tuple[bool, List[str]]:
        ok, missing = self.completeness(case)
        errors = sorted(self.validator.iter_errors(case or {}), key=lambda e: list(e.path))
        messages = [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors]
        return ok and not messages, missing + messages
