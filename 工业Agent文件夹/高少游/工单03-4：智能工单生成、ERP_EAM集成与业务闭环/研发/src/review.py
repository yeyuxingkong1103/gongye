# -*- coding: utf-8 -*-
"""风险分级与审核路由：电压等级 / 高处 / 动火 / 置信度。"""
def risk_level(high_voltage=False, height=False, hot_work=False, confidence=0.9):
    score = 0
    score += 2 if high_voltage else 0
    score += 2 if height else 0
    score += 1 if hot_work else 0
    score += 1 if confidence < 0.75 else 0
    if score >= 2:
        return {"level": "高", "need_review": True, "sla_hours": 2, "reason": "高压/高处作业或低置信"}
    if score == 1:
        return {"level": "中", "need_review": False, "sla_hours": 8, "reason": "动火或置信度偏低"}
    return {"level": "低", "need_review": False, "sla_hours": 24, "reason": "常规更换"}
