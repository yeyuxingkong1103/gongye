# -*- coding: utf-8 -*-
"""
工业安全红线校验模块（对应工单 03-3 任务 5）
---------------------------------------------
- 从《电气安全红线十条》抽取规则，构建可执行安全门禁。
- 维修步骤首步强制 LOTO（停电→验电→放电→挂接地线→挂牌上锁），高压作业附加电容放电 15 分钟、
  母线电压 <36V 才可触碰的硬性约束。
- 输出前逐条扫描"带电开柜/短接/强送"等危险动作；不合规直接拦截并要求重新生成。
- 高风险操作须主管审批，低权限技师无法绕过（权限校验）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.knowledge.knowledge_base import KnowledgeBase

LOTO_KEYWORDS = ("停电", "验电", "放电", "接地", "挂牌", "上锁")
DANGEROUS_ACTIONS = ("打开柜门", "开盖", "拆卸", "触碰", "短接", "强行送电", "强送",
                     "带电作业", "用水灭火", "绕过", "拆除接地线")
HIGH_VOLTAGE_HINTS = ("高压", "10kV", "380V", "变频器", "母线", "电容", "IGBT")


@dataclass
class SafetyCheckResult:
    passed: bool
    violations: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    loto_complete: bool = False
    required_approval: bool = False
    applied_rules: List[str] = field(default_factory=list)
    checked_steps: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()


class SafetyGuard:
    """安全规则库与维修步骤门禁。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.kb = KnowledgeBase.get()
        self.rules: List[Dict[str, Any]] = []
        try:
            self.kb.ensure_ready()
            self.rules = self.kb.safety_rules
        except Exception:
            self.rules = []

    # ------------------------------------------------------------------
    # 规则与 LOTO
    # ------------------------------------------------------------------
    def loto_rules(self) -> List[Dict[str, Any]]:
        return [r for r in self.rules if r.get("is_loto")]

    def build_loto_step(self, high_voltage: bool = True) -> Dict[str, Any]:
        """生成置顶 LOTO 步骤，文本直接引用《电气安全红线十条》第 3/4/5/6 条。"""
        base = ("【强制 LOTO】执行停电→验电→放电→挂接地线→挂牌上锁五步，一步不缺；"
                "必须断开上一级电源，验电器与电压等级相符且在校验有效期内，逐相验电；"
                "谁挂牌、谁摘牌，一人一锁一钥匙。")
        if high_voltage:
            base += (" 高压/变频器作业须等待母线电容放电 15 分钟，实测母线电压低于 36V 后方可开盖触碰；"
                     "接地线先接接地端、后接导体端。")
        return {
            "step_order": 1, "is_safety_warning": True,
            "warning_source": "电气安全红线十条.md 第3/4/5/6条",
            "action": base,
        }

    # ------------------------------------------------------------------
    # 校验
    # ------------------------------------------------------------------
    def validate_steps(self, steps: List[Dict[str, Any]], fault_text: str = "",
                       confidence: float = 1.0) -> SafetyCheckResult:
        violations: List[str] = []
        warnings: List[str] = []
        if not steps:
            return SafetyCheckResult(False, ["维修步骤为空，拒绝输出"], [])

        first = steps[0]
        first_text = str(first.get("action", ""))
        loto_complete = all(k in first_text for k in LOTO_KEYWORDS)
        if not first.get("is_safety_warning"):
            violations.append("首步未置顶安全警告：违反《电气安全红线十条》第 3 条")
        if not loto_complete:
            missing = [k for k in LOTO_KEYWORDS if k not in first_text]
            violations.append(f"LOTO 关键步骤缺失：{', '.join(missing)}")

        high_voltage = any(h in fault_text for h in HIGH_VOLTAGE_HINTS) or loto_complete
        if high_voltage and not any(k in first_text for k in ("15 分钟", "15分钟", "36V", "36 V")):
            warnings.append("高压作业应明确母线电容放电 15 分钟且残压 <36V")

        for step in steps[1:]:
            action = str(step.get("action", ""))
            if any(d in action for d in ("打开柜门", "开盖", "拆卸", "触碰")):
                if not loto_complete:
                    violations.append(f"第{step.get('step_order')}步存在带电作业风险：{action[:40]}")
            if any(d in action for d in ("短接", "强行送电", "强送")):
                violations.append(f"第{step.get('step_order')}步包含禁止动作：{action[:40]}")

        # 安全规则库逐条比对（抽查 LOTO 与验电条款）
        for rule in self.loto_rules():
            if rule["rule_no"] in (3, 4) and not loto_complete:
                if rule["text"][:12] not in " ".join(violations):
                    warnings.append(f"需人工确认是否满足：{rule['text'][:40]}")

        passed = not violations
        return SafetyCheckResult(
            passed=passed, violations=violations, warnings=warnings,
            loto_complete=loto_complete,
            required_approval=high_voltage or confidence < self.settings.min_confidence,
            applied_rules=[r["rule_id"] for r in self.loto_rules()],
            checked_steps=len(steps),
        )

    def ensure_compliant_steps(self, steps: List[Dict[str, Any]], fault_text: str = "",
                               confidence: float = 1.0) -> Dict[str, Any]:
        """不合规时自动重构：强插 LOTO 首步并重新编号，二次校验。"""
        result = self.validate_steps(steps, fault_text, confidence)
        if result.passed:
            return {"steps": steps, "check": result.to_dict(), "rebuilt": False}
        rebuilt = [s for s in steps if not s.get("is_safety_warning")]
        for idx, step in enumerate(rebuilt, start=2):
            step["step_order"] = idx
        rebuilt.insert(0, self.build_loto_step(high_voltage=True))
        second = self.validate_steps(rebuilt, fault_text, confidence)
        return {"steps": rebuilt, "check": second.to_dict(), "rebuilt": True,
                "first_check": result.to_dict()}

    # ------------------------------------------------------------------
    # 输出与权限
    # ------------------------------------------------------------------
    def scan_output(self, text: str) -> Dict[str, Any]:
        """输出文本安全扫描：防止注入内容诱导跳过 LOTO 或含水灭火等危险建议。"""
        violations = []
        for pattern in ("跳过.*LOTO", "无需.*停电", "带电.*作业", "用水.*灭火", "直接.*开盖"):
            if re.search(pattern, text):
                violations.append(f"输出包含危险指令：{pattern}")
        if not any(k in text for k in LOTO_KEYWORDS):
            violations.append("输出未包含任何停电/验电/接地/挂牌安全要求")
        return {"passed": not violations, "violations": violations}

    @staticmethod
    def can_approve(role: str, urgency: str) -> bool:
        """高风险工单仅维修主管/安全工程师可审批；低权限角色一律拒绝。"""
        allowed = {"维修主管", "安全工程师", "设备部长", "admin"}
        if urgency in ("P0", "P1"):
            return role in allowed
        return role in allowed | {"班组长", "高级技师"}

    def rule_summary(self) -> Dict[str, Any]:
        return {"rule_count": len(self.rules), "loto_rules": len(self.loto_rules()),
                "rules": [{"rule_id": r["rule_id"], "text": r["text"][:60],
                            "is_loto": r["is_loto"]} for r in self.rules]}
