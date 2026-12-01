"""安全守卫：维修步骤 LOTO 合规校验。

红线（《电气安全红线十条》第 3 条）：
1. 维修步骤首条必须是安全警告，且写明停电/断电、验电、放电、接地、挂牌上锁五要素；
2. 必须给出量化等待时间（≥15 分钟）与残压判据（<36V）；
3. 严禁出现带电插拔、带电清扫、带负荷拉闸等危险动作。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

# 五要素关键词（任一写法命中即算具备该要素）
LOTO_PATTERNS = {
    "停电/断电": r"停电|断电",
    "验电": r"验电",
    "放电": r"放电",
    "接地": r"接地",
    "挂牌上锁": r"挂牌上锁|挂牌|上锁",
}

# 量化参数：放电时间与残压判据
WAIT_PATTERN = r"15\s*(?:min|分钟|分)"
VOLT_PATTERN = r"36\s*V"

# 危险动作黑名单：出现即一票否决
DANGER_WORDS = ["带电插拔", "带电清扫", "带负荷拉闸"]


class SafetyGuard:
    """维修步骤安全校验器，同时向置信度公式提供安全完整度 k_safety。"""

    def __init__(self, danger_words: List[str] | None = None) -> None:
        self.danger_words = danger_words or DANGER_WORDS

    # ---------------------------------------------------------------- 单步校验
    def check_action(self, action: str) -> List[str]:
        """检查单个动作文本：返回问题列表（空表示通过）。"""
        issues = []
        for word in self.danger_words:
            if word in action:
                issues.append(f"命中危险动作黑名单：「{word}」")
        return issues

    def loto_missing(self, action: str) -> List[str]:
        """返回缺失的 LOTO 要素名称列表。"""
        return [name for name, pattern in LOTO_PATTERNS.items() if not re.search(pattern, action)]

    # ---------------------------------------------------------------- 整体校验
    def validate(self, steps: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
        """校验整套维修步骤，返回 (是否通过, 问题清单)。"""
        issues: List[str] = []
        if not steps:
            return False, ["维修步骤为空，无法执行安全校验"]

        # ① step_order 必须从 1 连续递增，防止步骤被裁剪后顺序错乱
        orders = [s.get("step_order") for s in steps]
        if orders != list(range(1, len(steps) + 1)):
            issues.append(f"step_order 必须从 1 连续递增，当前为 {orders}")

        # ② 首条必须是安全警告
        first = steps[0]
        if first.get("is_safety_warning") is not True:
            issues.append("首条步骤未标记 is_safety_warning=true，缺少 LOTO 前置")
        if not first.get("warning_source"):
            issues.append("首条步骤缺少 warning_source（须指向《电气安全红线十条》条款）")

        # ③ 首条必须覆盖 LOTO 五要素
        first_action = str(first.get("action", ""))
        missing = self.loto_missing(first_action)
        if missing:
            issues.append(f"首条 LOTO 要素缺失：{'、'.join(missing)}")

        # ④ 必须有量化判据：放电 15 分钟、残压 <36V
        if not re.search(WAIT_PATTERN, first_action):
            issues.append("首条未写明电容放电等待时间（要求 ≥15 分钟）")
        if not re.search(VOLT_PATTERN, first_action, re.IGNORECASE):
            issues.append("首条未写明残压判据（要求 <36V）")

        # ⑤ 全步骤扫描危险动作
        for step in steps:
            for msg in self.check_action(str(step.get("action", ""))):
                issues.append(f"第 {step.get('step_order')} 步 {msg}")

        return len(issues) == 0, issues

    # ------------------------------------------------------------ 置信度输入
    def completeness(self, steps: List[Dict[str, Any]]) -> float:
        """安全完整度 k_safety：齐全 1.0，部分缺项 0.5，缺失 0.0。"""
        if not steps:
            return 0.0
        first = steps[0]
        if first.get("is_safety_warning") is not True:
            return 0.0
        action = str(first.get("action", ""))
        missing = self.loto_missing(action)
        has_numbers = bool(re.search(WAIT_PATTERN, action)) and bool(re.search(VOLT_PATTERN, action, re.IGNORECASE))
        if not missing and has_numbers:
            return 1.0
        return 0.5
