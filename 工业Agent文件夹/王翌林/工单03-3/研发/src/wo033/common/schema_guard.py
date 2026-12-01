# -*- coding: utf-8 -*-
"""强制 JSON Schema 校验与受约束修复。

真实部署可使用 Outlines / vLLM Guided Decoding 做 token 级约束；本机未安装
Outlines（见 docs/结构化输出说明），因此实现等价的"受约束构造 + 校验 + 修复重试"：
1. 生成端按 Schema 字段白名单构造（``ConstrainedBuilder``）；
2. 输出端用 jsonschema 严格校验；
3. 缺字段/类型错误只在结构层修复，不补造证据；无法修复则拒绝输出并转人工。
"""
from __future__ import annotations

import copy
import json
from typing import Any, Dict, List, Tuple

import jsonschema

from .config import CONFIG
from .utils import extract_json, json_read


class SchemaValidationError(ValueError):
    """Schema 无法修复时抛出，由 Agent 转人工审核。"""


class SchemaGuard:
    """诊断 JSON 的校验、修复与六字段完整性检查。"""

    SIX_FIELDS = ("fault_classification", "confidence_score", "evidence_sources",
                  "repair_steps_with_safety", "required_spares", "estimated_hours_and_level")

    def __init__(self, schema_path=None) -> None:
        self.schema: Dict = json_read(schema_path or CONFIG.DIAGNOSIS_SCHEMA,
                                      default={}) or {}
        self.validator = jsonschema.Draft7Validator(self.schema)

    def validate(self, payload: Dict) -> Tuple[bool, List[str]]:
        errors = sorted(self.validator.iter_errors(payload), key=lambda e: list(e.path))
        return (not errors), [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}"
                              for e in errors]

    def missing_fields(self, payload: Dict) -> List[str]:
        return [key for key in self.SIX_FIELDS if key not in (payload or {})]

    def parse(self, text: str) -> Dict:
        data = extract_json(text)
        if data is None:
            raise SchemaValidationError("LLM 输出不是合法 JSON")
        return data

    def repair(self, payload: Dict, defaults: Dict) -> Tuple[Dict, List[str]]:
        """按 defaults 做结构修复，并强制六字段齐全。

        defaults 来自确定性诊断草稿（证据、置信度、安全步骤），不是凭空臆造。
        """
        data = copy.deepcopy(payload or {})
        log: List[str] = []
        for field in self.SIX_FIELDS:
            if field not in data or data[field] in (None, "", [], {}):
                if field in defaults:
                    data[field] = copy.deepcopy(defaults[field])
                    log.append(f"filled:{field}")
        # 数值/枚举类字段做边界收敛，不修改文字结论
        conf = data.get("confidence_score")
        try:
            data["confidence_score"] = max(0.0, min(1.0, float(conf)))
        except Exception:
            data["confidence_score"] = float(defaults.get("confidence_score", 0.5))
            log.append("coerced:confidence_score")
        steps = data.get("repair_steps_with_safety")
        if isinstance(steps, list):
            for idx, step in enumerate(steps, start=1):
                if isinstance(step, dict):
                    step["step_order"] = idx
                    step.setdefault("is_safety_warning", idx == 1)
                    step["action"] = str(step.get("action", "")).strip()
        return data, log

    def enforce(self, payload: Any, defaults: Dict) -> Dict:
        """解析 → 修复 → 校验；失败再修复一次，仍失败抛异常。"""
        if isinstance(payload, str):
            payload = self.parse(payload)
        data, log = self.repair(payload, defaults)
        ok, errors = self.validate(data)
        if ok:
            data["_schema_repair_log"] = log
            return self._strip_internal(data)
        data, log2 = self.repair(data, defaults)
        ok2, errors2 = self.validate(data)
        if not ok2:
            raise SchemaValidationError("Schema 校验失败: " + "; ".join(errors2[:4]))
        return self._strip_internal(data)

    @staticmethod
    def _strip_internal(data: Dict) -> Dict:
        data.pop("_schema_repair_log", None)
        return data


class ConstrainedBuilder:
    """Schema 受约束构造器：按字段白名单组装，等价于结构化生成后的强制约束。"""

    ALLOWED_STATUS = {"已确认", "待检测确认", "待验证"}
    ALLOWED_URGENCY = {"P0", "P1", "P2", "P3"}
    ALLOWED_STOCK = {"IN_STOCK", "PENDING_CHECK", "OUT_OF_STOCK", "NOT_REQUIRED"}

    @classmethod
    def build(cls, raw: Dict) -> Dict:
        raw = raw or {}
        fc = raw.get("fault_classification") or {}
        causes = []
        for item in fc.get("root_cause", []) or []:
            if not isinstance(item, dict):
                continue
            status = item.get("status") if item.get("status") in cls.ALLOWED_STATUS else "待验证"
            causes.append({"candidate": str(item.get("candidate", "")).strip(),
                           "status": status,
                           "support": [str(s) for s in (item.get("support") or [])][:6],
                           "confidence": float(item.get("confidence", 0.5) or 0.5)})
        if not causes:
            causes = [{"candidate": "现场证据不足，待补充检测", "status": "待验证",
                       "support": [], "confidence": 0.2}]
        est = raw.get("estimated_hours_and_level") or {}
        return {
            "fault_classification": {
                "device_id": str(fc.get("device_id", "") or "UNKNOWN"),
                "fault_type": str(fc.get("fault_type", "") or "设备异常（待现场确认）"),
                "fault_code": str(fc.get("fault_code", "") or ""),
                "root_cause": causes,
            },
            "confidence_score": max(0.0, min(1.0, float(raw.get("confidence_score", 0.0) or 0.0))),
            "evidence_sources": [e for e in (raw.get("evidence_sources") or []) if isinstance(e, dict)][:20],
            "repair_steps_with_safety": [
                {"step_order": idx, "is_safety_warning": bool(s.get("is_safety_warning", idx == 1)),
                 "action": str(s.get("action", "")).strip(),
                 "rule_ids": [str(r) for r in (s.get("rule_ids") or [])]}
                for idx, s in enumerate(raw.get("repair_steps_with_safety") or [], start=1)
                if isinstance(s, dict) and str(s.get("action", "")).strip()
            ],
            "required_spares": [
                {"part_no": str(s.get("part_no", "")).strip(),
                 "quantity": max(1, int(s.get("quantity", 1) or 1)),
                 "stock_status": s.get("stock_status") if s.get("stock_status") in cls.ALLOWED_STOCK
                 else "PENDING_CHECK"}
                for s in raw.get("required_spares") or [] if isinstance(s, dict)
            ],
            "estimated_hours_and_level": {
                "estimated_hours": min(24.0, max(0.1, float(est.get("estimated_hours", 2.0) or 2.0))),
                "urgency_level": est.get("urgency_level") if est.get("urgency_level") in cls.ALLOWED_URGENCY
                else "P2",
                "assignee_skill_required": str(est.get("assignee_skill_required")
                                               or "符合对应作业资质的电气维修人员"),
            },
        }
