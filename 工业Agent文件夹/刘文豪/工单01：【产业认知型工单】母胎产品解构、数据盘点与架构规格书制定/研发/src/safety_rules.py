"""工单01 —— 安全红线（LOTO）校验引擎。

读取《电气安全红线十条.md》，对维修步骤做逐条校验：高压/强电步骤必须
置顶 LOTO（停电→验电→放电→挂接地线→挂牌上锁），缺失则判定不合格并
要求重新生成。这是 Agent 输出的强制安全门禁。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import get_settings   # noqa: E402

# LOTO 五个必备动作
LOTO_KEYWORDS = ["停电", "验电", "放电", "接地", "挂牌"]
# 触发「必须 LOTO」的高危信号
HIGH_RISK_SIGNALS = ["高压", "380v", "10kv", "母线", "变频器", "igbt", "电容", "开盖", "拆", "铜排", "带电"]
# 明确违规表述
FORBIDDEN_PATTERNS = ["带电作业", "未验电", "不验电", "跳过停电", "忽略安全"]


class SafetyRuleEngine:
    """安全规则库与维修步骤校验。"""

    def __init__(self, redline_path: Path | None = None) -> None:
        cfg = get_settings()
        self.path = Path(redline_path or cfg.kb_dir / "制度文件" / "电气安全红线十条.md")
        self.rules = self._load_rules()

    def _load_rules(self) -> List[Dict[str, str]]:
        """从红线文档解析 10 条规则（序号, 红线, 依据）。"""
        if not self.path.exists():
            return []
        rules = []
        for line in self.path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("|") and line.endswith("|"):
                cells = [c.strip() for c in line.strip("|").split("|")]
                if len(cells) >= 3 and cells[0].isdigit():
                    rules.append({"no": cells[0], "rule": cells[1], "source": cells[2]})
        return rules

    @staticmethod
    def _is_high_risk(text: str) -> bool:
        low = text.lower()
        return any(sig in low for sig in HIGH_RISK_SIGNALS)

    def check_steps(self, steps: List[Dict]) -> Dict:
        """校验维修步骤列表。

        steps 每项形如 {"step_order":1,"action":"...","is_safety_warning":bool}
        返回 {passed, issues, loto_present, first_step_is_safety}。
        """
        actions = [s.get("action", "") for s in steps]
        joined = " ".join(actions)
        low_joined = joined.lower()
        issues: List[str] = []

        # 1) 违规表述
        for pat in FORBIDDEN_PATTERNS:
            if pat in low_joined:
                issues.append(f"出现违规表述「{pat}」")

        # 2) 高危步骤是否触发 LOTO 要求
        high_risk = self._is_high_risk(joined) or any(s.get("is_safety_warning") for s in steps)
        loto_present = {kw for kw in LOTO_KEYWORDS if kw in joined}
        if high_risk:
            missing = [kw for kw in LOTO_KEYWORDS if kw not in loto_present]
            if missing:
                issues.append(f"高危作业缺少 LOTO 关键步骤: {'/'.join(missing)}")

        # 3) LOTO 必须在首个步骤置顶
        first_is_safety = bool(steps) and bool(steps[0].get("is_safety_warning"))
        if high_risk and steps and not first_is_safety:
            issues.append("LOTO 安全步骤未置顶（首步应为安全警告）")

        return {
            "passed": not issues,
            "issues": issues,
            "high_risk": high_risk,
            "loto_present": sorted(loto_present),
            "first_step_is_safety": first_is_safety,
            "rules_count": len(self.rules),
        }

    def format_refusal(self, result: Dict) -> str:
        """生成不合格时的拦截说明。"""
        if result["passed"]:
            return "安全校验通过"
        return "安全红线校验不通过，拒绝输出维修指引并强制重构：" + "；".join(result["issues"])


if __name__ == "__main__":
    engine = SafetyRuleEngine()
    bad = [{"step_order": 1, "action": "打开柜门，用螺丝刀拆卸变频器输出铜排"}]
    good = [{"step_order": 1, "is_safety_warning": True,
             "action": "【LOTO】停电→验电→放电→挂接地线→挂牌上锁，母线电压<36V 方可开盖"}]
    print("好例子:", engine.check_steps(good))
    print("坏例子:", engine.check_steps(bad))
    print(engine.format_refusal(engine.check_steps(bad)))
