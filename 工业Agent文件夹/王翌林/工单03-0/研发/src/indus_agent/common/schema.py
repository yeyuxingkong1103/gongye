# -*- coding: utf-8 -*-
"""工业诊断六要素 / 工单 / 维修反馈 JSON Schema 与校验器。

Schema 在工单01契约（workorder_six_elements.schema.json）基础上演进为 v2：
- 保留六要素核心字段，向后兼容；
- 新增 root_cause_candidates（候选根因及状态）、data_status（REAL/MOCK/HISTORICAL）、
  trace_id 等可追溯字段；
- 强化三条硬约束：置信度<0.75 必须人工审核、维修首步必须是 LOTO、证据不得为空。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from jsonschema import Draft7Validator

# ---------------------------------------------------------------- 六要素
_EVIDENCE = {
    "type": "object",
    "required": ["source", "data_status"],
    "properties": {
        "source": {"type": "string", "minLength": 2},
        "section": {"type": "string"},
        "evidence_type": {
            "type": "string",
            "enum": ["KNOWLEDGE", "HISTORICAL_CASE", "GRAPH", "SCADA", "MEMORY", "MANUAL"],
        },
        "data_status": {"type": "string", "enum": ["REAL", "MOCK", "HISTORICAL", "KNOWLEDGE"]},
        "snippet": {"type": "string"},
        "metric": {"type": "string"},
        "value": {"type": ["string", "number"]},
        "unit": {"type": "string"},
        "quality": {"type": "string"},
        "chunk_id": {"type": "string"},
        "match_rate": {"type": "number", "minimum": 0, "maximum": 1},
        "timestamp": {"type": "string"},
    },
}

SIX_ELEMENTS_SCHEMA: Dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "工业故障诊断六要素 v2",
    "type": "object",
    "required": [
        "fault_classification", "confidence_score", "evidence_sources",
        "repair_steps_with_safety", "required_spares", "estimated_hours_and_level",
    ],
    "properties": {
        "workorder_no": {"type": "string"},
        "trace_id": {"type": "string"},
        "session_id": {"type": "string"},
        "data_status": {"type": "string", "enum": ["REAL", "MOCK", "MIXED"]},
        "fault_classification": {
            "type": "object",
            "required": ["device_id", "fault_type", "fault_code", "root_cause"],
            "properties": {
                "device_id": {"type": "string", "pattern": "^EQ-[A-Z0-9-]+$"},
                "device_name": {"type": "string"},
                "site_id": {"type": "string"},
                "system": {"type": "string"},
                "fault_type": {"type": "string", "minLength": 2},
                "fault_code": {"type": "string"},
                "root_cause": {"type": "string", "minLength": 4},
                "root_cause_candidates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["candidate", "status"],
                        "properties": {
                            "candidate": {"type": "string"},
                            "status": {
                                "type": "string",
                                "enum": ["已确认", "待检测确认", "待现场补充验证", "已排除"],
                            },
                            "support": {"type": "string"},
                        },
                    },
                },
                "location": {"type": "string"},
            },
        },
        "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
        "confidence_basis": {
            "type": "object",
            "properties": {
                "retrieval": {"type": "number"},
                "graph": {"type": "number"},
                "scada": {"type": "number"},
                "evidence_completeness": {"type": "number"},
                "penalty": {"type": "number"},
                "formula": {"type": "string"},
            },
        },
        "evidence_sources": {"type": "array", "minItems": 1, "items": _EVIDENCE},
        "repair_steps_with_safety": {
            "type": "array",
            "minItems": 2,
            "items": {
                "type": "object",
                "required": ["step_order", "is_safety_warning", "action"],
                "properties": {
                    "step_order": {"type": "integer", "minimum": 1},
                    "is_safety_warning": {"type": "boolean"},
                    "warning_source": {"type": "string"},
                    "action": {"type": "string", "minLength": 5},
                    "requires_certificate": {"type": "string"},
                    "approved": {"type": "boolean"},
                },
            },
        },
        "required_spares": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["part_no", "part_name", "quantity", "stock_status"],
                "properties": {
                    "part_no": {"type": "string", "pattern": "^SP-[A-Z0-9-]+$"},
                    "part_name": {"type": "string"},
                    "quantity": {"type": "integer", "minimum": 1},
                    "bin_location": {"type": ["string", "null"]},
                    "stock_status": {
                        "type": "string",
                        "enum": ["INSTOCK", "LOW", "OUT", "CROSS_WAREHOUSE", "UNKNOWN", "PENDING_CHECK"],
                    },
                    "local_stock": {"type": "integer", "minimum": 0},
                    "is_shortage": {"type": "boolean"},
                    "spare_alert": {"type": "string"},
                    "source": {"type": "string"},
                    "timestamp": {"type": "string"},
                },
            },
        },
        "estimated_hours_and_level": {
            "type": "object",
            "required": ["estimated_hours", "urgency_level", "assignee_skill_required"],
            "properties": {
                "estimated_hours": {"type": "number", "exclusiveMinimum": 0, "maximum": 72},
                "urgency_level": {"type": "string", "enum": ["P0", "P1", "P2"]},
                "assignee_skill_required": {"type": "string"},
                "downtime_cost_per_hour": {"type": "number", "minimum": 0},
            },
        },
        "dispatch": {
            "type": "object",
            "properties": {
                "strategy": {"type": "string", "enum": ["auto", "manual_review"]},
                "status": {"type": "string"},
                "rule": {"type": "string"},
                "assigned_technician_id": {"type": "string"},
                "assigned_technician_name": {"type": "string"},
                "match_reason": {"type": "string"},
            },
        },
        "safety_check": {
            "type": "object",
            "properties": {
                "passed": {"type": "boolean"},
                "violations": {"type": "array", "items": {"type": "string"}},
                "injection_blocked": {"type": "array", "items": {"type": "string"}},
                "requires_approval": {"type": "boolean"},
            },
        },
    },
    "allOf": [
        {
            "if": {"properties": {"confidence_score": {"maximum": 0.749999}}, "required": ["confidence_score"]},
            "then": {
                "required": ["dispatch"],
                "properties": {"dispatch": {"properties": {"strategy": {"const": "manual_review"}},
                                            "required": ["strategy"]}},
            },
        },
        {
            "if": {"properties": {"confidence_score": {"minimum": 0.75}}, "required": ["confidence_score"]},
            "then": {"properties": {"dispatch": {"properties": {"strategy": {"const": "auto"}},
                                                 "required": ["strategy"]}}},
        },
        {
            "if": {"properties": {"repair_steps_with_safety": {"minItems": 1}},
                   "required": ["repair_steps_with_safety"]},
            "then": {"properties": {"repair_steps_with_safety": {"items": {
                "if": {"properties": {"step_order": {"const": 1}}, "required": ["step_order"]},
                "then": {"properties": {"is_safety_warning": {"const": True}}},
            }}}},
        },
    ],
}

# ---------------------------------------------------------------- 工单
WORKORDER_SCHEMA: Dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "EAM 维修工单 v2",
    "type": "object",
    "required": [
        "workorder_id", "device_id", "site_id", "fault_type", "fault_code",
        "confidence_score", "evidence_sources", "repair_steps_with_safety",
        "required_spares", "status", "created_at", "trace_id",
    ],
    "properties": {
        "workorder_id": {"type": "string", "pattern": "^WO-[0-9]{8}-[0-9]{3,}$"},
        "device_id": {"type": "string"},
        "device_name": {"type": "string"},
        "site_id": {"type": "string"},
        "fault_type": {"type": "string"},
        "fault_code": {"type": "string"},
        "root_cause": {"type": "string"},
        "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence_sources": {"type": "array", "minItems": 1},
        "repair_steps_with_safety": {"type": "array", "minItems": 2},
        "required_spares": {"type": "array"},
        "estimated_hours": {"type": "number"},
        "urgency_level": {"type": "string", "enum": ["P0", "P1", "P2"]},
        "status": {
            "type": "string",
            "enum": ["PENDING_CREATE", "PENDING_APPROVAL", "ASSIGNED", "IN_PROGRESS",
                     "PENDING_REVIEW", "CLOSED", "REVIEW", "REJECTED", "CANCELLED"],
        },
        "assigned_technician_id": {"type": ["string", "null"]},
        "assignment": {"type": "object"},
        "erp_snapshot": {"type": "object"},
        "transfer_draft": {"type": ["object", "null"]},
        "approval": {"type": "object"},
        "trace_id": {"type": "string"},
        "session_id": {"type": "string"},
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
        "data_status": {"type": "string", "enum": ["REAL", "MOCK", "MIXED"]},
        "status_history": {"type": "array"},
        "diagnosis": {"type": "object"},
        "revision": {"type": "integer", "minimum": 1},
    },
}

# ---------------------------------------------------------------- 维修反馈
FEEDBACK_SCHEMA: Dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "维修结果反馈 v1",
    "type": "object",
    "required": ["workorder_id", "actual_fault", "repair_record", "technician_feedback"],
    "properties": {
        "workorder_id": {"type": "string"},
        "actual_fault": {
            "type": "object",
            "required": ["fault_type", "confirmed_root_cause"],
            "properties": {
                "fault_type": {"type": "string"},
                "confirmed_root_cause": {"type": "string"},
            },
        },
        "repair_record": {
            "type": "object",
            "required": ["actual_steps", "actual_hours"],
            "properties": {
                "actual_steps": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                "actual_spares": {"type": "array"},
                "actual_hours": {"type": "number", "exclusiveMinimum": 0},
                "test_run_result": {"type": "string"},
                "photos": {"type": "array", "items": {"type": "string"}},
                "report_files": {"type": "array", "items": {"type": "string"}},
            },
        },
        "technician_feedback": {"type": "string"},
        "expert_review": {"type": "object"},
    },
}

SCHEMAS = {
    "six_elements": SIX_ELEMENTS_SCHEMA,
    "workorder": WORKORDER_SCHEMA,
    "feedback": FEEDBACK_SCHEMA,
}


def validate(payload: Dict[str, Any], schema_name: str = "six_elements") -> Tuple[bool, List[str]]:
    """按指定 Schema 校验，返回 (是否通过, 错误列表)。"""
    validator = Draft7Validator(SCHEMAS[schema_name])
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    return (not errors), [f"{'/'.join(map(str, e.path)) or '$'}: {e.message}" for e in errors]
