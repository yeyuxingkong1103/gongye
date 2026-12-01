# -*- coding: utf-8 -*-
"""pytest 公共夹具。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))


def sample_diagnosis(confidence: float = 0.82) -> dict:
    return {
        "trace_id": "TEST-TRACE-001", "session_id": "TEST-SESSION-001", "data_status": "MOCK",
        "fault_classification": {
            "device_id": "EQ-PORT-CRANE-03", "device_name": "港口门机主起升机构",
            "site_id": "华东", "system": "变频/驱动", "fault_type": "变频器过流故障",
            "fault_code": "ERR04", "root_cause": "IGBT 模块异常",
            "root_cause_candidates": [{"candidate": "IGBT 模块异常", "status": "待检测确认"}],
        },
        "confidence_score": confidence,
        "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 21",
                              "evidence_type": "HISTORICAL_CASE", "data_status": "KNOWLEDGE"}],
        "repair_steps_with_safety": [
            {"step_order": 1, "is_safety_warning": True,
             "action": "停电→验电→放电→挂接地线→挂牌上锁，实测残压<36V"},
            {"step_order": 2, "is_safety_warning": False, "action": "摇测输出电缆绝缘并记录"},
        ],
        "required_spares": [{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT模块",
                             "quantity": 1, "stock_status": "PENDING_CHECK"}],
        "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1",
                                      "assignee_skill_required": "高压电工持证"},
        "dispatch": {"strategy": "auto" if confidence >= 0.75 else "manual_review",
                     "status": "PENDING_APPROVAL"},
        "safety_check": {"passed": True, "violations": [], "requires_approval": True},
    }
