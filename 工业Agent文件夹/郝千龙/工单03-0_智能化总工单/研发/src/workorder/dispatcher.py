# -*- coding: utf-8 -*-
"""智能派工引擎（工单 03-4 任务 3）。

两级策略：
1. **硬性过滤**：基地、在岗、资质证书、负荷上限 —— 任一不满足直接淘汰；
2. **加权评分**：技能匹配 40 + 经验 25 + 负荷 20 + 同基地 15。

所有评分项与淘汰原因均返回，便于主管复核，禁止"黑盒派单"。
"""

from __future__ import annotations

from typing import Any, Dict, List


class DispatchEngine:
    """维修人员匹配与排序。"""

    WEIGHTS = {"skill": 40, "experience": 25, "load": 20, "site": 15}

    def __init__(self, weights: Dict[str, float] | None = None) -> None:
        self.weights = {**self.WEIGHTS, **(weights or {})}

    # ------------------------------------------------------------------
    @staticmethod
    def _hard_filter(tech: Dict[str, Any], workorder: Dict[str, Any]) -> str:
        """返回淘汰原因；空字符串表示通过。"""
        if not tech.get("on_shift"):
            return "当前不在岗"
        if tech.get("site") != workorder.get("site_id"):
            return "不在同一基地"
        if tech.get("current_load", 0) >= tech.get("max_load", 1):
            return "负荷已满"
        required = workorder.get("required_skill")
        if required and required not in tech.get("skills", []):
            return f"缺少资质：{required}"
        return ""

    # ------------------------------------------------------------------
    def score(self, tech: Dict[str, Any], workorder: Dict[str, Any]) -> Dict[str, Any]:
        """计算加权得分并给出解释。"""
        required = workorder.get("required_skill")
        skill_score = self.weights["skill"] if required in tech.get("skills", []) else 0.0
        exp_score = min(tech.get("experience_years", 0), 10) / 10 * self.weights["experience"]
        max_load = max(1, tech.get("max_load", 1))
        load_score = (1 - tech.get("current_load", 0) / max_load) * self.weights["load"]
        site_score = self.weights["site"] if tech.get("site") == workorder.get("site_id") else 0.0
        total = round(skill_score + exp_score + load_score + site_score, 2)
        return {
            "tech_id": tech["tech_id"], "name": tech["name"],
            "score": total,
            "breakdown": {
                "skill": round(skill_score, 2), "experience": round(exp_score, 2),
                "load": round(load_score, 2), "site": round(site_score, 2),
            },
            "current_load": tech.get("current_load"), "max_load": max_load,
            "skills": tech.get("skills", []),
        }

    # ------------------------------------------------------------------
    def rank(self, technicians: List[Dict[str, Any]], workorder: Dict[str, Any]
             ) -> Dict[str, Any]:
        """过滤 + 打分 + 排序，返回推荐与淘汰清单。"""
        eligible, rejected = [], []
        for tech in technicians:
            reason = self._hard_filter(tech, workorder)
            if reason:
                rejected.append({"tech_id": tech["tech_id"], "name": tech["name"],
                                 "reason": reason})
            else:
                eligible.append(self.score(tech, workorder))
        eligible.sort(key=lambda x: x["score"], reverse=True)
        return {
            "recommended": eligible[0] if eligible else None,
            "candidates": eligible,
            "rejected": rejected,
            "requires_approval": bool(workorder.get("high_risk")),
            "rule_note": "高风险作业必须由主管审批后才能派工",
        }
