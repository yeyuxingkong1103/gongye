# -*- coding: utf-8 -*-
"""标准工单 JSON Schema 校验（jsonschema 严格模式）。"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple

import jsonschema

from ..common.config import CONFIG
from ..common.utils import json_read

# EAM 六要素（缺一不得建单）
SIX_ELEMENTS = ("fault_classification", "confidence_score", "evidence_sources",
                "repair_steps_with_safety", "required_spares",
                "estimated_hours_and_level")


class WorkOrderSchema:
    """工单 Schema 校验与六要素完整性检查。"""

    def __init__(self, schema_path: Path | str | None = None) -> None:
        self.path = Path(schema_path) if schema_path else CONFIG.WORKORDER_SCHEMA
        self.schema: Dict = json_read(self.path, default={}) or {}
        self.validator = jsonschema.Draft7Validator(self.schema)

    def validate(self, payload: Dict) -> Tuple[bool, List[str]]:
        errors = sorted(self.validator.iter_errors(payload or {}),
                        key=lambda e: list(e.path))
        return (not errors), [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}"
                              for e in errors]

    def missing_elements(self, payload: Dict) -> List[str]:
        payload = payload or {}
        missing = [key for key in SIX_ELEMENTS if payload.get(key) in (None, "", [], {})]
        fc = payload.get("fault_classification") or {}
        for key in ("device_id", "fault_type", "fault_code"):
            if not fc.get(key):
                missing.append(f"fault_classification.{key}")
        est = payload.get("estimated_hours_and_level") or {}
        for key in ("estimated_hours", "urgency_level", "assignee_skill_required"):
            if not est.get(key):
                missing.append(f"estimated_hours_and_level.{key}")
        return missing

    def assert_valid(self, payload: Dict) -> Dict:
        ok, errors = self.validate(payload)
        if not ok:
            from ..common.errors import ValidationError

            raise ValidationError("工单 Schema 校验失败", details={"errors": errors[:8]})
        return payload
