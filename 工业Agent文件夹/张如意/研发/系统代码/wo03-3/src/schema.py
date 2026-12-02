"""强制 JSON 输出：六字段 Schema 严格校验（工单任务5）。

六字段：fault_classification / confidence_score / evidence_sources /
repair_steps_with_safety / required_spares / estimated_hours_and_level。
不依赖 Outlines/vLLM（本机无），用确定性 Schema 校验器实现受约束输出，
并把"未使用 Guided Decoding"作为降级项写入文档（诚实清单）。
"""
from __future__ import annotations

import json

from state import DATA_STATUS

FIELDS = (
    "fault_classification", "confidence_score", "evidence_sources",
    "repair_steps_with_safety", "required_spares", "estimated_hours_and_level",
)

DIAGNOSIS_SCHEMA = {
    "type": "object",
    "required": list(FIELDS),
    "additionalProperties": False,
    "properties": {
        "fault_classification": {
            "type": "object",
            "required": ["device_id", "fault_type", "fault_code", "root_cause"],
            "properties": {
                "device_id": {"type": "string"},
                "fault_type": {"type": "string"},
                "fault_code": {"type": "string"},
                "root_cause": {
                    "type": "array", "minItems": 1,
                    "items": {"type": "object", "required": ["candidate", "status"],
                              "properties": {"candidate": {"type": "string"},
                                             "status": {"type": "string"},
                                             "data_status": {"type": "string"}}},
                },
            },
        },
        "confidence_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "evidence_sources": {
            "type": "array", "minItems": 1,
            "items": {"type": "object", "required": ["source"],
                      "properties": {"source": {"type": "string"},
                                     "section": {"type": "string"},
                                     "data_status": {"enum": list(DATA_STATUS)},
                                     "source_type": {"enum": ["KNOWLEDGE", "MEMORY"]},
                                     "value": {}, "metric": {}, "quality": {}}},
        },
        "repair_steps_with_safety": {
            "type": "array", "minItems": 1,
            "items": {"type": "object", "required": ["step_order", "action"],
                      "properties": {"step_order": {"type": "integer"},
                                     "is_safety_warning": {"type": "boolean"},
                                     "action": {"type": "string"},
                                     "need_supervisor_approval": {"type": "boolean"}}},
        },
        "required_spares": {
            "type": "array",
            "items": {"type": "object", "required": ["part_no", "quantity", "stock_status"],
                      "properties": {"part_no": {"type": "string"},
                                     "quantity": {"type": "number"},
                                     "stock_status": {"type": "string"}}},
        },
        "estimated_hours_and_level": {
            "type": "object",
            "required": ["estimated_hours", "urgency_level", "assignee_skill_required"],
            "properties": {"estimated_hours": {"type": "number"},
                           "urgency_level": {"type": "string"},
                           "assignee_skill_required": {"type": "string"}},
        },
    },
}


def _check_field(name: str, value) -> str | None:
    if name == "fault_classification":
        if not isinstance(value, dict):
            return "fault_classification 非对象"
        miss = [k for k in ("device_id", "fault_type", "fault_code", "root_cause") if k not in value]
        if miss:
            return "缺 " + "/".join(miss)
        if not isinstance(value["root_cause"], list) or not value["root_cause"]:
            return "root_cause 为空"
        for rc in value["root_cause"]:
            if not isinstance(rc, dict) or "candidate" not in rc or "status" not in rc:
                return "root_cause 项缺 candidate/status"
        return None
    if name == "confidence_score":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "confidence_score 非数值"
        if not 0.0 <= float(value) <= 1.0:
            return "confidence_score 越界"
        return None
    if name == "evidence_sources":
        if not isinstance(value, list) or not value:
            return "evidence_sources 为空"
        for e in value:
            if not isinstance(e, dict) or not e.get("source"):
                return "证据缺 source"
            if e.get("data_status") not in DATA_STATUS:
                return "证据 data_status 非法"
        return None
    if name == "repair_steps_with_safety":
        if not isinstance(value, list) or not value:
            return "维修步骤为空"
        for s in value:
            if not isinstance(s, dict) or "step_order" not in s or "action" not in s:
                return "维修步骤缺 step_order/action"
        if value[0].get("is_safety_warning") is not True:
            return "首步未标记 is_safety_warning"
        return None
    if name == "required_spares":
        if not isinstance(value, list):
            return "required_spares 非数组"
        for s in value:
            if not isinstance(s, dict) or not all(k in s for k in ("part_no", "quantity", "stock_status")):
                return "备件项缺 part_no/quantity/stock_status"
        return None
    if name == "estimated_hours_and_level":
        if not isinstance(value, dict):
            return "estimated_hours_and_level 非对象"
        miss = [k for k in ("estimated_hours", "urgency_level", "assignee_skill_required")
                if k not in value]
        if miss:
            return "缺 " + "/".join(miss)
        return None
    return "未知字段"


def validate_diagnosis(obj: dict) -> dict:
    """严格校验六字段，返回逐字段结果与合规率（分母=6）。"""
    errors: dict[str, str] = {}
    if not isinstance(obj, dict):
        return {"valid": False, "errors": {"root": "非对象"}, "field_valid": {},
                "compliance_rate": 0.0, "field_count": 6}
    for k in FIELDS:
        if k not in obj:
            errors[k] = "字段缺失"
        else:
            err = _check_field(k, obj[k])
            if err:
                errors[k] = err
    unknown = [k for k in obj if k not in FIELDS]
    if unknown:
        errors["additionalProperties"] = "多余字段: " + "/".join(unknown)
    field_valid = {k: (k not in errors) for k in FIELDS}
    passed = sum(field_valid.values())
    return {
        "valid": not errors,
        "errors": errors,
        "field_valid": field_valid,
        "compliance_rate": round(passed / len(FIELDS), 4),
        "field_count": len(FIELDS),
        "passed_fields": passed,
        "schema": "wo03-3-diagnosis-v1",
    }


def parse_and_validate(text: str) -> tuple[dict | None, dict]:
    """解析模型/规则输出的 JSON 文本并校验（容错 ```json 代码块）。"""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        if raw.startswith("json"):
            raw = raw[4:]
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, {"valid": False, "errors": {"json_parse": str(e)}, "compliance_rate": 0.0}
    return obj, validate_diagnosis(obj)
