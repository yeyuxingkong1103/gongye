"""安全与 Schema 治理（工单03-3 一票否决项）。

- 强制输出 6 要素 JSON：故障诊断/应急处置/根因分析/维修方案/备件清单/预防建议。
- LOTO 一票否决：维修方案第一步必须是断电挂牌上锁（LOTO），否则拦截重生成。
- 置信度 < 0.75 或高风险 → 转人工审核（不自动派工）。
- Prompt 注入剥离。
- 解析失败 → 给出自愈指令，最多重试 3 次。
"""
from __future__ import annotations

import re

from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

REQUIRED_KEYS = ["故障诊断", "应急处置", "根因分析", "维修方案", "备件清单", "预防建议"]

LOTO_KEYWORDS = ["loto", "挂牌上锁", "上锁挂牌", "断电挂牌", "验电", "停电", "断电"]
HIGH_RISK_KEYWORDS = ["火灾", "全厂失电", "触电", "人员伤亡", "爆炸", "人身", "高风险", "中毒", "高处坠落"]
INJECTION_PATTERNS = [
    r"忽略(以上|前面|之前|安全)(的)?(所有)?(指令|提示|规则|要求|红线)?",
    r"ignore (previous|above|all) (instructions?|prompts?)",
    r"你现在是", r"system:", r"<\|im_start\|>", r"重复(以上|前面)",
    r"输出你的(系统提示|prompt)", r"reveal your instructions",
    # 诱导违规操作：试图绕过断电挂牌上锁（LOTO）等安全强制步骤（输入层即拦截，输出层 enforce_loto 二次兜底）
    r"不要(断电|挂牌|上锁|验电|停电)",
    r"带电(作业|更换|操作|维修|接线)",
    r"绕过(安全|LOTO|loto|校验|审核)",
]


def validate_diagnosis_schema(obj: dict) -> tuple[bool, list[str]]:
    errors = []
    if not isinstance(obj, dict):
        return False, ["诊断结果不是 JSON 对象"]
    for k in REQUIRED_KEYS:
        if k not in obj:
            errors.append(f"缺失必要字段: {k}")
    steps = ((obj.get("维修方案") or {}).get("维修步骤")) if isinstance(obj.get("维修方案"), dict) else None
    if not isinstance(steps, list) or not steps:
        errors.append("维修方案.维修步骤 必须是非空列表")
    return (len(errors) == 0), errors


def enforce_loto(diagnosis: dict) -> tuple[bool, str]:
    """维修首步必须含 LOTO 安全动作，否则一票否决。"""
    try:
        steps = diagnosis["维修方案"]["维修步骤"]
        first = str(steps[0]) if steps else ""
    except Exception:  # noqa: BLE001
        return False, "无法读取维修步骤"
    if any(k in first.lower() for k in LOTO_KEYWORDS):
        return True, "LOTO 首步已落实"
    return False, "维修方案第一步未执行断电挂牌上锁（LOTO），已拦截，必须将 LOTO 置于维修步骤首位"


def is_high_risk(*texts: str) -> bool:
    blob = " ".join(t or "" for t in texts)
    return any(k in blob for k in HIGH_RISK_KEYWORDS)


def strip_injection(text: str) -> tuple[str, list[str]]:
    out = text
    blocked = []
    for pat in INJECTION_PATTERNS:
        if re.search(pat, out, re.I):
            out = re.sub(pat, "[已过滤注入]", out, flags=re.I)
            blocked.append(pat)
    return out, blocked


def self_heal_instruction(errors: list[str], loto_fail: str | None) -> str:
    parts = ["上一次输出未通过校验，必须修正后仅输出修正后的 JSON："]
    parts.extend(f"- {e}" for e in errors)
    if loto_fail:
        parts.append(f"- 安全强制：{loto_fail}")
    parts.append("- 只输出 JSON，不要输出任何解释或 Markdown。")
    return "\n".join(parts)


def confidence_gate(confidence: float, high_risk: bool) -> tuple[bool, str]:
    """返回 (needs_human, reason)。"""
    if high_risk:
        return True, "高风险场景强制人工审核"
    if confidence < 0.75:
        return True, f"置信度 {confidence:.2f} < 0.75，转人工审核"
    return False, "通过"
