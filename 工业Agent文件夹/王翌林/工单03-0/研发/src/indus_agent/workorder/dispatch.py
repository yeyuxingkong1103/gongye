# -*- coding: utf-8 -*-
"""任务3：智能派工（资质硬过滤 + 加权评分）。

评分：Score = 0.4*S(技能) + 0.2*E(经验) + 0.2*W(负荷) + 0.2*L(位置)
必须先做资质/基地/负荷硬过滤，再评分；无资质人员无论得分多高都不得入选。
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional

from ..common.config import CONFIG


class Dispatcher:
    """维修人员匹配器。"""

    def __init__(self) -> None:
        base = json.loads((CONFIG.INTEGRATION_DIR / "eam_technicians_mock.json").read_text(encoding="utf-8"))
        extra = json.loads((CONFIG.DATA_DIR / "integration" / "technician_overrides.json").read_text(encoding="utf-8"))
        self.technicians = base["technicians"] + extra["technicians"]

    @staticmethod
    def _skill_score(skills: List[str], required_skills: List[str]) -> float:
        if not required_skills:
            return 0.5
        hits = sum(1 for r in required_skills if any(r in s or s in r for s in skills))
        return hits / len(required_skills)

    @staticmethod
    def _experience_score(t: Dict) -> float:
        return min(1.0, (len(t.get("skills", [])) + len(t.get("certificates", []))) / 6.0)

    @staticmethod
    def _workload_score(t: Dict) -> float:
        cap = max(1, int(t.get("max_load", 1)))
        return max(0.0, 1.0 - int(t.get("current_load", 0)) / cap)

    @staticmethod
    def _location_score(t: Dict, site: str) -> float:
        if t.get("site") != site:
            return 0.0
        return max(0.0, 1.0 - min(1.0, float(t.get("distance_km", 5)) / 10.0))

    def recommend(self, site: str, required_certificates: List[str],
                  required_skills: Optional[List[str]] = None, limit: int = 3) -> Dict:
        required_skills = required_skills or []
        candidates, excluded = [], []
        for t in self.technicians:
            reasons = []
            if t.get("site") != site:
                reasons.append(f"基地不符（{t.get('site')}）")
            missing_certs = [c for c in required_certificates if c not in t.get("certificates", [])]
            if missing_certs:
                reasons.append(f"缺少资质：{', '.join(missing_certs)}")
            if int(t.get("current_load", 0)) >= int(t.get("max_load", 1)):
                reasons.append("负荷已满")
            if reasons:
                excluded.append({"technician_id": t["technician_id"], "name": t["name"],
                                 "reasons": reasons})
                continue
            s = self._skill_score(t.get("skills", []), required_skills)
            e = self._experience_score(t)
            w = self._workload_score(t)
            l = self._location_score(t, site)
            score = 0.4 * s + 0.2 * e + 0.2 * w + 0.2 * l
            candidates.append({
                "technician_id": t["technician_id"], "name": t["name"],
                "site": t.get("site"), "certificates": t.get("certificates", []),
                "current_load": t.get("current_load"), "max_load": t.get("max_load"),
                "scores": {"S": round(s, 3), "E": round(e, 3), "W": round(w, 3), "L": round(l, 3)},
                "total_score": round(score, 4),
                "match_reason": (f"持{','.join(t.get('certificates', []))}；技能匹配 {s:.0%}；"
                                 f"负荷 {t.get('current_load')}/{t.get('max_load')}；距离 {t.get('distance_km')}km"),
            })
        candidates.sort(key=lambda x: x["total_score"], reverse=True)
        return {
            "site": site, "required_certificates": required_certificates,
            "required_skills": required_skills,
            "recommendations": candidates[:limit],
            "excluded": excluded,
            "hard_filter_passed": all(
                all(c in r["certificates"] for c in required_certificates)
                for r in candidates[:limit]),
            "rule": "资质/基地/负荷硬过滤优先于加权评分",
        }

    def assert_no_unqualified(self, result: Dict) -> bool:
        """校验推荐名单无人缺少必需资质（派工资质硬约束验收点）。"""
        required = result.get("required_certificates", [])
        return all(all(c in r.get("certificates", []) for c in required)
                   for r in result.get("recommendations", []))
