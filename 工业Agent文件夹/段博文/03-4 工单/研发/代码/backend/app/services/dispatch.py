"""
工单03-4 智能派工服务。

规则：先做资质硬性过滤（不满足证书/不在岗/跨基地一律排除），再做加权评分：
    Score = 0.35×技能资质匹配度 S + 0.25×维修经验 E + 0.20×工作负荷适配度 W + 0.20×基地位置适配度 L
禁止“资质不足但其他维度得分高”的人员被选中。Agent 只生成推荐名单，必须由主管确认。
"""
import json
from typing import Dict, List

from app import config

TECH_FILE = config.DATA_DIR / "technicians.json"

# 故障类型 → 所需技能关键词
SKILL_MAP = {
    "变频器": ["变频器", "电气维修"],
    "电机": ["电机", "电气维修"],
    "轴承": ["轴承", "机械维修"],
    "PLC": ["PLC", "电气维修"],
}
DEFAULT_CERT = "低压电工作业证"


class DispatchService:
    def __init__(self):
        self.data = json.loads(TECH_FILE.read_text(encoding="utf-8"))

    @staticmethod
    def required_certifications(fault_type: str, requires_approval: bool) -> List[str]:
        """按作业风险确定资质要求；高风险电气作业必须有低压电工证。"""
        return [DEFAULT_CERT] if requires_approval else []

    def _skill_score(self, tech: Dict, fault_type: str) -> float:
        wanted = set()
        for key, skills in SKILL_MAP.items():
            if key in fault_type:
                wanted.update(skills)
        if not wanted:
            wanted = {"电气维修"}
        matched = len(wanted.intersection(set(tech["skills"])))
        return matched / len(wanted)

    def recommend(self, site: str, fault_type: str, certifications: List[str],
                  limit: int = 3) -> Dict:
        """返回推荐名单 + 被硬性排除的人员及原因。"""
        excluded, scored = [], []
        for tech in self.data["technicians"]:
            missing = [cert for cert in certifications if cert not in tech["certifications"]]
            if missing:
                excluded.append({"technician_id": tech["technician_id"], "name": tech["name"],
                                 "reason": "缺少资质：" + "、".join(missing)})
                continue
            if not tech.get("on_duty", False):
                excluded.append({"technician_id": tech["technician_id"], "name": tech["name"], "reason": "当前不在岗"})
                continue
            if tech["site"] != site:
                excluded.append({"technician_id": tech["technician_id"], "name": tech["name"], "reason": "跨基地调度需额外审批"})
                continue

            skill = self._skill_score(tech, fault_type)
            experience = min(1.0, tech["experience_years"] / 10)
            workload = max(0.0, 1 - tech["current_load"] / max(1, tech["max_load"]))
            location = 1.0 if tech["site"] == site else 0.4
            score = (config.DISPATCH_WEIGHTS["skill"] * skill
                     + config.DISPATCH_WEIGHTS["experience"] * experience
                     + config.DISPATCH_WEIGHTS["workload"] * workload
                     + config.DISPATCH_WEIGHTS["location"] * location)
            if skill <= 0:
                excluded.append({"technician_id": tech["technician_id"], "name": tech["name"],
                                 "reason": "技能不匹配"})
                continue
            scored.append({
                "technician_id": tech["technician_id"], "name": tech["name"],
                "site": tech["site"], "skills": tech["skills"],
                "certifications": tech["certifications"], "experience_years": tech["experience_years"],
                "current_load": f"{tech['current_load']}/{tech['max_load']}",
                "score": round(score, 4),
                "breakdown": {"S_skill": round(skill, 3), "E_experience": round(experience, 3),
                              "W_workload": round(workload, 3), "L_location": round(location, 3)},
                "reason": f"技能匹配度 {skill:.0%}、经验 {tech['experience_years']} 年、"
                          f"负荷 {tech['current_load']}/{tech['max_load']}、证书齐全",
            })
        scored.sort(key=lambda row: row["score"], reverse=True)
        return {"candidates": scored[:limit], "excluded": excluded,
                "required_certifications": certifications,
                "weights": config.DISPATCH_WEIGHTS,
                "min_score": config.MIN_DISPATCH_SCORE,
                "data_status": "MOCK"}

    def get_technician(self, technician_id: str) -> Dict:
        for tech in self.data["technicians"]:
            if tech["technician_id"] == technician_id:
                return tech
        return {}


_service = None


def get_dispatch() -> DispatchService:
    global _service
    if _service is None:
        _service = DispatchService()
    return _service
