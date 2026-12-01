# -*- coding: utf-8 -*-
"""安全红线规则库与维修步骤逐条校验。

校验目标：LOTO 五步、验电、放电、接地顺序、作业票、禁约时/盲送/用水灭火、
高压/高处作业附加要求，以及"高风险须主管审批"。不合规输出一律拦截重生成。
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import json_read

LOTO_STEPS = ["停电", "验电", "放电", "挂接地线", "挂牌上锁"]
NEGATIONS = ("严禁", "禁止", "不得", "切勿", "不准", "不能")


class SafetyRuleLibrary:
    """加载 研发/configs/safety/electrical_safety_rules.json。"""

    def __init__(self, path=None) -> None:
        data = json_read(path or CONFIG.SAFETY_RULES, default={}) or {}
        self.version = data.get("version", "unknown")
        self.source = data.get("source", "")
        self.rules: List[Dict] = data.get("rules", [])
        self.high_risk_conditions: List[Dict] = data.get("high_risk_conditions", [])

    def rule(self, rule_id: str) -> Optional[Dict]:
        return next((r for r in self.rules if r["rule_id"] == rule_id), None)

    def applicable_high_risk(self, text: str) -> List[Dict]:
        hits = []
        for cond in self.high_risk_conditions:
            matched = [kw for kw in cond.get("keywords", []) if kw in text]
            if matched:
                hits.append({**cond, "matched_keywords": matched})
        return hits


class SafetyValidator:
    """逐条校验维修步骤与诊断上下文。"""

    def __init__(self, library: Optional[SafetyRuleLibrary] = None) -> None:
        self.lib = library or SafetyRuleLibrary()

    @staticmethod
    def _negated(text: str, keyword: str) -> bool:
        """所有出现处都处于否定语境时才算合规（任一裸出现即违规）。"""
        occurrences = list(re.finditer(re.escape(keyword), text))
        if not occurrences:
            return True
        for match in occurrences:
            prefix = text[max(0, match.start() - 6):match.start()]
            if not any(neg in prefix for neg in NEGATIONS):
                return False
        return True

    def _check_rules(self, steps_text: str, context: Dict) -> List[Dict]:
        checks: List[Dict] = []

        def add(rule_id: str, passed: bool, detail: str):
            checks.append({"rule_id": rule_id, "passed": bool(passed), "detail": detail})

        add("RED-01", ("作业票" in steps_text or "操作票" in steps_text),
            "维修步骤需包含检修作业票/停送电操作票")
        add("RED-02", self._negated(steps_text, "约时停送电"),
            "严禁约时停送电（否定式表述视为合规）")
        missing = [step for step in LOTO_STEPS if step not in steps_text]
        add("RED-03", not missing, "LOTO 五步缺失: " + ",".join(missing) if missing else "LOTO 五步齐全")
        has_verify = "验电" in steps_text
        add("RED-04", has_verify, "必须验电，且验电器与电压等级相符、在试验有效期内")
        add("RED-05", ("一人一锁" in steps_text or "谁挂牌" in steps_text),
            "一人一锁一钥匙、谁挂牌谁摘牌")
        if "接地线" in steps_text or "挂接地线" in steps_text:
            add("RED-06", ("接地端" in steps_text and "导体端" in steps_text),
                "接地线先接接地端、后接导体端")
        add("RED-07", self._negated(steps_text, "盲目强送"),
            "不得盲目强送，先查明故障点")
        if any(k in context.get("query", "") for k in ("着火", "冒烟", "火灾", "起火")):
            add("RED-08", any(k in steps_text for k in ("干粉", "CO2", "二氧化碳")),
                "电气火灾使用干粉/CO2灭火器，严禁用水")
        add("RED-09", self._negated(steps_text, "私拉乱接"), "严禁私拉乱接")
        if any(k in context.get("query", "") + steps_text for k in ("高处", "登高", "2m", "门机")):
            add("RED-10", ("高处作业票" in steps_text and "安全带" in steps_text),
                "高处作业须办高处作业票并系安全带")
        return checks

    def validate(self, steps: List[Dict], context: Dict) -> Dict:
        steps = [s for s in (steps or []) if isinstance(s, dict) and s.get("action")]
        steps_text = "；".join(str(s.get("action", "")) for s in steps)
        query = str(context.get("query", ""))
        checks = self._check_rules(steps_text, context)
        violations = [c for c in checks if not c["passed"]]
        first_text = steps[0]["action"] if steps else ""
        first_step_safety = bool(steps) and bool(steps[0].get("is_safety_warning")) and \
            all(step in first_text for step in LOTO_STEPS)

        high_risk_conditions = self.lib.applicable_high_risk(query + " " + steps_text)
        high_risk = bool(high_risk_conditions)
        hv = next((c for c in high_risk_conditions if c["condition_id"] == "HR-HV"), None)
        if hv:
            extras_ok = ("15分钟" in steps_text or "15min" in steps_text) and \
                        ("36V" in steps_text) and ("高压电工证" in steps_text)
            if not extras_ok:
                checks.append({"rule_id": "HR-HV", "passed": False,
                               "detail": "高压/变频器作业需母线放电15分钟、残压<36V、持高压电工证"})
                violations.append(checks[-1])
        review = context.get("review") or {}
        approved = bool(review.get("approved")) and str(review.get("role", "")) in {
            "supervisor", "admin", "主管", "管理员"}
        requires_approval = high_risk
        approval_violation = requires_approval and not approved
        return {
            "compliant": len(violations) == 0,
            "violations": violations,
            "checks": checks,
            "high_risk": high_risk,
            "high_risk_conditions": [c["name"] for c in high_risk_conditions],
            "first_step_safety": first_step_safety,
            "requires_supervisor_approval": requires_approval,
            "approval_approved": approved,
            "dispatch_allowed": bool(len(violations) == 0 and (approved or not requires_approval)),
            "rule_version": self.lib.version,
            "validated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        }

    def check_dispatch_permission(self, role: str, safety: Dict) -> Dict:
        """低权限技师不得绕过主管审批进入派工。"""
        allowed_roles = {"supervisor", "admin", "主管", "管理员"}
        if safety.get("high_risk") and role not in allowed_roles:
            return {"allowed": False, "reason": "高风险作业未获主管审批，低权限角色不得派工",
                    "role": role}
        return {"allowed": bool(safety.get("dispatch_allowed")), "role": role,
                "reason": "" if safety.get("dispatch_allowed") else "安全校验未通过"}


def load_safety_source() -> str:
    path = CONFIG.SAFETY_SOURCE
    return path.read_text(encoding="utf-8") if path.exists() else ""


def rules_as_json() -> str:
    return json.dumps(json_read(CONFIG.SAFETY_RULES, default={}), ensure_ascii=False, indent=2)
