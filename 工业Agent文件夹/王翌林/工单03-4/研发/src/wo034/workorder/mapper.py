# -*- coding: utf-8 -*-
"""诊断结果 -> EAM 工单字段映射。

映射表同时作为交付文档的数据字典（``FIELD_MAP`` 可直接导出 Markdown）。
只做确定性字段搬运与归一化，不臆造证据、不修改诊断结论。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ..common.config import site_name

FIELD_MAP: List[Dict[str, str]] = [
    {"diagnosis": "fault_classification.device_id", "workorder": "fault_classification.device_id",
     "rule": "必填，缺失即拦截"},
    {"diagnosis": "fault_classification.device_name", "workorder": "fault_classification.device_name",
     "rule": "缺失时回填 device_id"},
    {"diagnosis": "fault_classification.fault_type / fault_code", "workorder": "fault_classification.fault_type / fault_code",
     "rule": "必填，用于 EAM 故障分类"},
    {"diagnosis": "fault_classification.root_cause[]", "workorder": "fault_classification.root_cause[]",
     "rule": "统一为对象数组，保留候选根因与置信度"},
    {"diagnosis": "confidence_score", "workorder": "confidence_score", "rule": "0~1 截断"},
    {"diagnosis": "evidence_sources[]", "workorder": "evidence_sources[]",
     "rule": "至少 1 条，保留来源与时间戳"},
    {"diagnosis": "repair_steps_with_safety[]", "workorder": "repair_steps_with_safety[]",
     "rule": "按 step_order 重排；首步必须为安全步骤"},
    {"diagnosis": "required_spares[]", "workorder": "required_spares[]",
     "rule": "part_no + quantity 必填，库存状态初始 PENDING_CHECK"},
    {"diagnosis": "estimated_hours_and_level", "workorder": "estimated_hours_and_level",
     "rule": "工时 0.1~72h，等级 P0~P3"},
    {"diagnosis": "site_id", "workorder": "site_id", "rule": "中文基地名，EAM 调用时转英文编码"},
]


class DiagnosisMapper:
    """把 03-3 六字段诊断 JSON 映射为工单核心字段。"""

    @staticmethod
    def normalize_root_cause(items: Any) -> List[Dict]:
        out: List[Dict] = []
        for item in items or []:
            if isinstance(item, str):
                out.append({"candidate": item.strip(), "status": "待验证",
                            "support": [], "confidence": 0.5})
            elif isinstance(item, dict) and item.get("candidate"):
                out.append({
                    "candidate": str(item["candidate"]).strip(),
                    "status": item.get("status") or "待验证",
                    "support": [str(s) for s in (item.get("support") or [])][:8],
                    "confidence": round(float(item.get("confidence", 0.5) or 0.5), 3),
                })
        return out or [{"candidate": "现场证据不足，待补充检测", "status": "待验证",
                        "support": [], "confidence": 0.2}]

    @classmethod
    def map(cls, diagnosis: Dict, site_id: str = "") -> Dict:
        diagnosis = diagnosis or {}
        fc = diagnosis.get("fault_classification") or {}
        est = diagnosis.get("estimated_hours_and_level") or {}
        spares = []
        for item in diagnosis.get("required_spares") or []:
            if not isinstance(item, dict) or not item.get("part_no"):
                continue
            spares.append({
                "part_no": str(item["part_no"]).strip(),
                "part_name": str(item.get("part_name") or item.get("name") or "").strip(),
                "quantity": max(1, int(item.get("quantity", 1) or 1)),
                "stock_status": item.get("stock_status") or "PENDING_CHECK",
                "local_stock": item.get("local_stock"),
                "is_shortage": item.get("is_shortage"),
                "bin_location": item.get("bin_location"),
                "stock_data_status": item.get("stock_data_status") or "PENDING_CHECK",
            })
        steps = []
        for idx, step in enumerate(diagnosis.get("repair_steps_with_safety") or [], start=1):
            if not isinstance(step, dict):
                continue
            steps.append({
                "step_order": idx,
                "is_safety_warning": bool(step.get("is_safety_warning")),
                "action": str(step.get("action", "")).strip(),
                "warning_source": step.get("warning_source", ""),
                "rule_ids": step.get("rule_ids") or [],
            })
        site = site_name(site_id or diagnosis.get("site_id") or "")
        return {
            "source": diagnosis.get("source") or "03-3-Diagnosis-Agent",
            "site_id": site,
            "fault_classification": {
                "device_id": str(fc.get("device_id") or "").strip(),
                "device_name": str(fc.get("device_name") or fc.get("device_id") or "").strip(),
                "fault_type": str(fc.get("fault_type") or "").strip(),
                "fault_code": str(fc.get("fault_code") or "").strip(),
                "root_cause": cls.normalize_root_cause(fc.get("root_cause")),
                "system": str(fc.get("system") or "").strip(),
                "location": str(fc.get("location") or "").strip(),
            },
            "confidence_score": max(0.0, min(1.0, float(diagnosis.get("confidence_score", 0.0) or 0.0))),
            "evidence_sources": [e for e in (diagnosis.get("evidence_sources") or [])
                                 if isinstance(e, dict)][:20],
            "repair_steps_with_safety": steps,
            "required_spares": spares,
            "estimated_hours_and_level": {
                "estimated_hours": min(72.0, max(0.1, float(est.get("estimated_hours", 2.0) or 2.0))),
                "urgency_level": est.get("urgency_level") if est.get("urgency_level") in
                {"P0", "P1", "P2", "P3"} else "P2",
                "assignee_skill_required": str(est.get("assignee_skill_required")
                                               or "符合对应作业资质的电气维修人员"),
                "downtime_cost_per_hour": float(est.get("downtime_cost_per_hour", 0) or 0),
            },
            "trace_id": diagnosis.get("trace_id", ""),
        }

    @staticmethod
    def field_map_markdown() -> str:
        lines = ["| 诊断字段 | 工单字段 | 映射规则 |", "|---|---|---|"]
        for row in FIELD_MAP:
            lines.append(f"| `{row['diagnosis']}` | `{row['workorder']}` | {row['rule']} |")
        return "\n".join(lines)
