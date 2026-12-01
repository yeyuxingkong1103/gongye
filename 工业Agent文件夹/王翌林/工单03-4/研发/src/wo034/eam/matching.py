# -*- coding: utf-8 -*-
"""维修人员智能匹配：先资质硬过滤，再加权评分。

score = 0.4*S + 0.3*E + 0.2*W + 0.1*L
- S 技能资质匹配度：持证(0.5) + 故障关键词命中技能标签(0.5)
- E 故障维修经验：历史维修次数与完成工单数归一化
- W 工作负荷适配度：1 - current_load / max_load
- L 基地及地理位置适配度：同基地按距离衰减，跨基地仅 0.1

硬过滤：缺少 required_cert、非当班人员一律排除，不参与评分。
"""
from __future__ import annotations

from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import clamp

SKILL_KEYWORDS = ("变频器", "IGBT", "高压", "PLC", "伺服", "电机", "配电", "传感器",
                  "机械", "工业通讯", "过流")


class TechnicianMatcher:
    """确定性的派工评分器（可解释、可单测）。"""

    def __init__(self, weights: Optional[Dict[str, float]] = None) -> None:
        self.weights = weights or dict(CONFIG.SCORE_WEIGHTS)
        total = sum(self.weights.values()) or 1.0
        self.weights = {k: v / total for k, v in self.weights.items()}

    @staticmethod
    def _keywords(workorder: Dict) -> List[str]:
        payload = workorder.get("payload") or workorder
        fc = payload.get("fault_classification") or {}
        text = f"{fc.get('fault_type', '')} {fc.get('fault_code', '')} " \
               f"{fc.get('location', '')} {fc.get('system', '')}"
        hits = [kw for kw in SKILL_KEYWORDS if kw in text]
        return hits or ["电气"]

    def _skill_score(self, tech: Dict, required_cert: str, keywords: List[str]) -> Dict:
        cert_ok = bool(required_cert) and required_cert in (tech.get("certificates") or [])
        skills = " ".join(tech.get("skills") or [])
        hits = [kw for kw in keywords if kw in skills]
        cert_part = 0.5 if cert_ok else 0.0
        skill_part = 0.5 * min(1.0, len(hits) / 2.0) if hits else 0.0
        return {"score": round(cert_part + skill_part, 4), "cert_ok": cert_ok,
                "skill_hits": hits}

    @staticmethod
    def _experience_score(tech: Dict) -> float:
        exp = float(tech.get("repair_experience", 0) or 0)
        done = float(tech.get("completed_orders", 0) or 0)
        return clamp((exp / 100.0) * 0.6 + (done / 80.0) * 0.4)

    @staticmethod
    def _workload_score(tech: Dict) -> float:
        max_load = max(1, int(tech.get("max_load", 1) or 1))
        current = max(0, int(tech.get("current_load", 0) or 0))
        return clamp(1.0 - current / max_load)

    @staticmethod
    def _location_score(tech: Dict, workorder: Dict) -> float:
        payload = workorder.get("payload") or workorder
        target_site = payload.get("site_id") or workorder.get("site_id")
        if tech.get("site") != target_site:
            return 0.1
        distance = float(tech.get("distance_km", 5) or 5)
        return clamp(1.0 - distance / 10.0)

    def score_one(self, tech: Dict, workorder: Dict) -> Dict:
        payload = workorder.get("payload") or workorder
        required_cert = (payload.get("estimated_hours_and_level") or {}).get(
            "assignee_skill_required", "")
        keywords = self._keywords(payload)
        skill = self._skill_score(tech, required_cert, keywords)
        exp = self._experience_score(tech)
        workload = self._workload_score(tech)
        location = self._location_score(tech, payload)
        total = (self.weights["skill"] * skill["score"]
                 + self.weights["experience"] * exp
                 + self.weights["workload"] * workload
                 + self.weights["location"] * location)
        return {
            "technician_id": tech.get("technician_id"), "name": tech.get("name"),
            "site": tech.get("site"), "shift": tech.get("shift"),
            "score": round(total, 4),
            "breakdown": {"S_skill": round(skill["score"], 4),
                          "E_experience": round(exp, 4),
                          "W_workload": round(workload, 4),
                          "L_location": round(location, 4)},
            "skill_hits": skill["skill_hits"],
            "cert_ok": skill["cert_ok"],
            "current_load": tech.get("current_load"),
            "max_load": tech.get("max_load"),
            "distance_km": tech.get("distance_km"),
        }

    def recommend(self, workorder: Dict, technicians: List[Dict]) -> Dict:
        payload = workorder.get("payload") or workorder
        required_cert = (payload.get("estimated_hours_and_level") or {}).get(
            "assignee_skill_required", "")
        recommendations: List[Dict] = []
        excluded: List[Dict] = []
        for tech in technicians:
            reasons: List[str] = []
            certs = tech.get("certificates") or []
            if required_cert and required_cert not in certs:
                reasons.append(f"缺少必需资质：{required_cert}")
            if not tech.get("on_duty", True):
                reasons.append("当前不在排班（非当班）")
            if len(certs) == 0:
                reasons.append("无人作业资质")
            if reasons:
                excluded.append({"technician_id": tech.get("technician_id"),
                                 "name": tech.get("name"), "site": tech.get("site"),
                                 "reasons": reasons})
                continue
            item = self.score_one(tech, payload)
            item["match_reason"] = self._reason(item, required_cert, payload)
            recommendations.append(item)
        recommendations.sort(key=lambda x: (-x["score"], x["distance_km"] or 99))
        top = recommendations[: CONFIG.MAX_CANDIDATES]
        return {
            "workorder_id": payload.get("workorder_id") or workorder.get("workorder_id"),
            "required_cert": required_cert,
            "weights": self.weights,
            "hard_filter": "缺少作业资质或非当班人员直接排除（不参与加权）",
            "recommendations": top,
            "excluded": excluded,
            "recommended_technician_id": top[0]["technician_id"] if top else None,
            "scored_at": payload.get("updated_at"),
        }

    @staticmethod
    def _reason(item: Dict, required_cert: str, payload: Dict) -> str:
        fc = payload.get("fault_classification") or {}
        parts = []
        if required_cert:
            parts.append(f"持有{required_cert}")
        if item["skill_hits"]:
            parts.append("技能命中：" + "、".join(item["skill_hits"]))
        parts.append(f"负荷 {item['current_load']}/{item['max_load']}")
        parts.append(f"距设备 {item['distance_km']}km")
        parts.append(f"综合得分 {item['score']:.3f}")
        return f"{fc.get('fault_code', '')} 维修匹配：" + "；".join(parts)
