"""工单 Schema 与智能生成：承接 03-3 诊断 Agent 的六要素 JSON。

设计要点：
1. 六要素字段名与 wo03-3/src/schema.py:FIELDS 完全一致，可无缝承接。
2. 生成标准工单号 WO-YYYYMMDD-NNN；幂等由 storage 的唯一键保证。
3. 三类拦截：诊断不完整 / 证据缺失 / 安全校验失败；另加低置信度 <0.75 转人工红线。
4. 所有业务数据均标注 data_status=MOCK（ERP/EAM/SCADA 全 MOCK，无真实现场）。
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from common.config import MOCK, REAL_KB, HISTORICAL_CASE

# 六要素（与 wo03-3 对齐）
FIELDS = (
    "fault_classification", "confidence_score", "evidence_sources",
    "repair_steps_with_safety", "required_spares", "estimated_hours_and_level",
)

WORKORDER_META_FIELDS = (
    "workorder_id", "idempotency_key", "device_id", "site_id", "fault_type",
    "fault_code", "status", "created_at", "created_by", "source_module",
    "data_status", "inventory_check", "dispatch", "repair_record",
    "expert_review", "timeline",
)

# 工单状态机（显式流转，见 eam.py）
STATES = ("待创建", "待审批", "已派工", "维修中", "待审核", "已关闭")

# 《电气安全红线十条》第 3 条 LOTO 五步（事实底座，REAL_KB）
LOTO_STEPS = ("停电", "验电", "放电", "挂接地线", "挂牌上锁")

CONFIDENCE_THRESHOLD = 0.75

DATA_STATUS_ENUM = (REAL_KB, MOCK, HISTORICAL_CASE)

CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def make_workorder_id(date: str | None = None, seq: int = 1) -> str:
    """WO-YYYYMMDD-NNN，seq 为当日三位流水号。"""
    day = date or datetime.now(CST).strftime("%Y%m%d")
    return f"WO-{day}-{int(seq):03d}"


def idempotency_of(diagnosis: dict, session_id: str = "") -> str:
    """由诊断内容 + 会话生成稳定幂等键；重试同一请求得到同一工单号。"""
    core = {
        "device_id": diagnosis.get("fault_classification", {}).get("device_id", ""),
        "fault_code": diagnosis.get("fault_classification", {}).get("fault_code", ""),
        "fault_type": diagnosis.get("fault_classification", {}).get("fault_type", ""),
        "session_id": session_id,
    }
    blob = "|".join(str(v) for v in core.values())
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def validate_diagnosis(diagnosis: dict) -> dict:
    """承接六要素并做必填/类型/证据/安全/置信度校验。

    返回 blocked=True 时禁止建单；compliance_rate 分母固定为 6。
    """
    errors: dict[str, str] = {}
    blocked: list[str] = []

    if not isinstance(diagnosis, dict):
        return {"valid": False, "blocked": True, "errors": {"root": "诊断非对象"},
                "blocked_reasons": ["DIAG_NOT_OBJECT"], "field_valid": {},
                "compliance_rate": 0.0, "field_count": 6, "passed_fields": 0}

    fc = diagnosis.get("fault_classification")
    if not isinstance(fc, dict):
        errors["fault_classification"] = "非对象"
    else:
        miss = [k for k in ("device_id", "fault_type", "fault_code", "root_cause") if k not in fc]
        if miss:
            errors["fault_classification"] = "缺 " + "/".join(miss)
        elif not isinstance(fc["root_cause"], list) or not fc["root_cause"]:
            errors["fault_classification"] = "root_cause 为空"

    conf = diagnosis.get("confidence_score")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        errors["confidence_score"] = "非数值"
    elif not 0.0 <= float(conf) <= 1.0:
        errors["confidence_score"] = "越界"
    elif float(conf) < CONFIDENCE_THRESHOLD:
        blocked.append("LOW_CONFIDENCE")

    ev = diagnosis.get("evidence_sources")
    if not isinstance(ev, list) or not ev:
        errors["evidence_sources"] = "证据缺失"
        blocked.append("EVIDENCE_MISSING")
    else:
        for e in ev:
            if not isinstance(e, dict) or not e.get("source"):
                errors["evidence_sources"] = "证据缺 source"
                blocked.append("EVIDENCE_MISSING")
                break
            if e.get("data_status") not in DATA_STATUS_ENUM:
                errors["evidence_sources"] = "证据 data_status 非法"
                blocked.append("EVIDENCE_MISSING")
                break

    steps = diagnosis.get("repair_steps_with_safety")
    if not isinstance(steps, list) or not steps:
        errors["repair_steps_with_safety"] = "维修步骤为空"
        blocked.append("SAFETY_GATE_FAIL")
    else:
        first = steps[0]
        if not isinstance(first, dict) or first.get("is_safety_warning") is not True:
            errors["repair_steps_with_safety"] = "首步未标记 is_safety_warning"
            blocked.append("SAFETY_GATE_FAIL")
        else:
            action = str(first.get("action", ""))
            missing_loto = [s for s in LOTO_STEPS if s not in action]
            if missing_loto:
                errors["repair_steps_with_safety"] = "LOTO 缺步：" + "/".join(missing_loto)
                blocked.append("SAFETY_GATE_FAIL")

    spares = diagnosis.get("required_spares")
    if not isinstance(spares, list):
        errors["required_spares"] = "非数组"
    else:
        for s in spares:
            if not isinstance(s, dict) or not all(k in s for k in ("part_no", "quantity", "stock_status")):
                errors["required_spares"] = "备件项缺 part_no/quantity/stock_status"
                break

    est = diagnosis.get("estimated_hours_and_level")
    if not isinstance(est, dict):
        errors["estimated_hours_and_level"] = "非对象"
    else:
        miss = [k for k in ("estimated_hours", "urgency_level", "assignee_skill_required") if k not in est]
        if miss:
            errors["estimated_hours_and_level"] = "缺 " + "/".join(miss)

    field_valid = {k: (k not in errors) for k in FIELDS}
    passed = sum(field_valid.values())
    if errors:
        blocked.append("INCOMPLETE_DIAGNOSIS")
    # 去重且保持顺序
    blocked = list(dict.fromkeys(blocked))
    valid = not errors and not blocked
    return {
        "valid": valid,
        "blocked": not valid,
        "errors": errors,
        "blocked_reasons": blocked,
        "field_valid": field_valid,
        "compliance_rate": round(passed / len(FIELDS), 4),
        "field_count": len(FIELDS),
        "passed_fields": passed,
        "schema": "wo03-4-workorder-v1",
        "threshold": CONFIDENCE_THRESHOLD,
    }


def generate_workorder(
    diagnosis: dict,
    *,
    site_id: str = "East_China",
    workorder_id: str | None = None,
    idempotency_key: str | None = None,
    operator: str = "system",
    source_module: str = "wo03-3",
) -> dict:
    """生成标准工单；校验不通过时返回 ok=False 且不产出工单。"""
    v = validate_diagnosis(diagnosis)
    if not v["valid"]:
        return {"ok": False, "workorder": None, "validation": v}

    fc = diagnosis["fault_classification"]
    wo = {
        "workorder_id": workorder_id or make_workorder_id(),
        "idempotency_key": idempotency_key or idempotency_of(diagnosis),
        "device_id": fc["device_id"],
        "site_id": site_id,
        "fault_type": fc["fault_type"],
        "fault_code": fc["fault_code"],
        "status": STATES[0],
        "created_at": now_iso(),
        "created_by": operator,
        "source_module": source_module,
        "data_status": MOCK,
        "inventory_check": None,
        "dispatch": None,
        "repair_record": None,
        "expert_review": {"status": "PENDING", "reviewer": None, "decision": None,
                          "reviewed_at": None, "kb_eligible": False},
        "timeline": [],
        "knowledge_sources": [
            {"source": e.get("source", ""), "data_status": e.get("data_status", MOCK),
             "source_type": e.get("source_type", "KNOWLEDGE")}
            for e in diagnosis["evidence_sources"]
        ],
    }
    for k in FIELDS:
        wo[k] = diagnosis[k]
    return {"ok": True, "workorder": wo, "validation": v}


def workorder_schema() -> dict:
    """标准工单 JSON Schema（供 MCP/文档引用）。"""
    return {
        "type": "object",
        "required": list(FIELDS) + list(WORKORDER_META_FIELDS[:10]),
        "additionalProperties": True,
        "properties": {
            "workorder_id": {"type": "string", "pattern": r"^WO-\d{8}-\d{3}$"},
            "device_id": {"type": "string"},
            "site_id": {"type": "string"},
            "fault_type": {"type": "string"},
            "fault_code": {"type": "string"},
            "status": {"type": "string", "enum": list(STATES)},
            "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
            "evidence_sources": {"type": "array", "minItems": 1},
            "repair_steps_with_safety": {"type": "array", "minItems": 1},
            "required_spares": {"type": "array"},
            "estimated_hours_and_level": {"type": "object"},
            "fault_classification": {"type": "object"},
            "data_status": {"type": "string", "enum": [MOCK]},
        },
        "x-six-elements": list(FIELDS),
        "x-integration-note": "承接 wo03-3 六要素 JSON；ERP/EAM/SCADA 均为 MOCK。",
    }


def _loto_text(steps: list[dict]) -> str:
    return str(steps[0].get("action", "")) if steps else ""


def safety_gate_report(diagnosis: dict) -> dict:
    """安全校验独立入口，便于前端/测试查看拦截细节。"""
    steps = diagnosis.get("repair_steps_with_safety", []) if isinstance(diagnosis, dict) else []
    first = steps[0] if steps and isinstance(steps[0], dict) else {}
    action = str(first.get("action", ""))
    missing = [s for s in LOTO_STEPS if s not in action]
    return {
        "passed": bool(first.get("is_safety_warning")) and not missing,
        "loto_steps": list(LOTO_STEPS),
        "missing": missing,
        "first_step": action[:120],
        "note": "首步必须为完整 LOTO 五步（《电气安全红线十条》第3条）；缺步拦截建单。",
    }
