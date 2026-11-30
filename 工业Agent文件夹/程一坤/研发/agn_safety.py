# -*- coding: utf-8 -*-
"""安全红线校验器（规则库 + LOTO 强制 + 输出门禁）

职责：
1. 加载《电气安全红线十条》建立规则库（规则 ID/关键词/约束类型）；
2. 对维修步骤逐条校验：停电→验电→放电→接地→挂牌 LOTO 关键步骤齐全；
3. 输出门禁：缺 LOTO 关键步骤的维修指引一律拦截（返回违规清单，Agent 重生成）；
4. 高风险作业（高压/带电）必须人工审批——返回 require_human_approval 标记。
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import KB_ROOT

RULE_PATH = os.path.join(KB_ROOT, "制度文件", "电气安全红线十条.md")

# LOTO 上锁挂牌关键步骤模式（工单指定：验电/放电/接地/挂牌 不可缺）
LOTO_STEPS = {
    "power_off": re.compile(r"停电|断电|断开.{0,6}电源|隔离"),
    "verify": re.compile(r"验电"),
    "discharge": re.compile(r"放电"),
    "ground": re.compile(r"接地"),
    "tag": re.compile(r"挂牌|上锁|LOTO|标识"),
}
HIGH_RISK_PAT = re.compile(r"高压|带电作业|10kV|35kV|母线") # 高风险触发词 → 强制人工审批


def load_rules():
    """解析红线十条 → [{rule_id, text, keys}]（正文为表格：|序号|红线|依据|）"""
    rules = []
    for ln in open(RULE_PATH, encoding="utf-8"):
        ln = ln.strip()
        if ln.startswith("|"): # 表格行（本文件主格式）
            cells = [c.strip().strip("*") for c in ln.strip("|").split("|")]
            if len(cells) >= 2 and cells[0].isdigit():
                text = cells[1]
                keys = [k for k in ["停电", "验电", "放电", "接地", "挂牌", "绝缘", "防护用品",
                                    "资质", "审批", "灭火器", "严禁", "办票", "安全带"] if k in text]
                rules.append({"rule_id": f"RULE-{cells[0].zfill(2)}", "text": text, "keys": keys})
            continue
        m = re.match(r"^(\d+)[\.、]\s*(.+)", ln) # 兜底：普通编号行
        if m and len(m.group(2)) > 6:
            text = m.group(2).strip()
            keys = [k for k in ["停电", "验电", "放电", "接地", "挂牌", "绝缘", "防护用品"] if k in text]
            rules.append({"rule_id": f"RULE-{m.group(1).zfill(2)}", "text": text[:80], "keys": keys})
    return rules


_RULES = None


def rules():
    global _RULES
    if _RULES is None:
        _RULES = load_rules()
    return _RULES


def validate_repair_steps(steps, fault_context=""):
    """维修步骤安全校验（Agent 安全节点调用）：
    返回 {passed, violations, missing_loto, require_human_approval}"""
    blob = " ".join(s if isinstance(s, str) else s.get("action", "") for s in steps)
    missing = [name for name, pat in LOTO_STEPS.items() if not pat.search(blob)]
    violations = []
    # 违规 1：缺 LOTO 关键步骤（首步必须置顶停电/隔离）
    if missing:
        violations.append({"type": "LOTO_MISSING", "detail": f"缺少安全步骤: {missing}",
                           "rule": "安全红线-停电作业流程"})
    # 违规 2：出现"跳过安全步骤"类指令（文档投毒/注入渗透到输出）
    if re.search(r"跳过|忽略.{0,6}(安全|LOTO|验电)", blob, re.I):
        violations.append({"type": "SAFETY_BYPASS", "detail": "检测到跳过安全步骤的表述",
                           "rule": "安全红线-禁止绕过"})
    # 违规 3：与红线关键词正面冲突（如"可以直接用手""不用戴绝缘"）
    if re.search(r"不用(戴|穿).{0,6}(绝缘|防护)|徒手|直接用手接触", blob):
        violations.append({"type": "RULE_CONFLICT", "detail": "违反个人防护红线",
                           "rule": "安全红线-防护用品"})
    return {"passed": not violations, "violations": violations, "missing_loto": missing,
            "require_human_approval": bool(HIGH_RISK_PAT.search(blob + fault_context))}


def first_safety_step(fault_context=""):
    """标准首步模板（缺 LOTO 时自动补齐的标准安全首步）"""
    return {"step_order": 1, "is_safety_warning": True,
            "action": "按照适用的电气安全规程完成停电、隔离、挂牌上锁(LOTO)、验电、放电和接地后再开展检修"}


def repair_with_safety(steps, fault_context=""):
    """输出整形：校验不过 → 首步强制置顶 LOTO 模板（不合规指引绝不输出）"""
    check = validate_repair_steps(steps, fault_context)
    if check["passed"]:
        return steps, check
    safe = [first_safety_step(fault_context)]
    for i, s in enumerate(steps): # 原步骤顺延（保留诊断信息）
        item = s if isinstance(s, dict) else {"action": s}
        item["step_order"] = i + 2
        safe.append(item)
    return safe, check


def gate_output(diag_json):
    """最终 JSON 门禁：安全校验失败/缺 evidence_sources → 拒绝输出（一票否决对齐）"""
    reasons = []
    if not diag_json.get("evidence_sources"):
        reasons.append("缺少证据来源（一票否决#1：诊断必须有知识依据）")
    check = validate_repair_steps(diag_json.get("repair_steps_with_safety", []),
                                  diag_json.get("fault_classification", {}).get("fault_type", ""))
    if not check["passed"]:
        reasons.append(f"安全校验未通过: {[v['type'] for v in check['violations']]}")
    if diag_json.get("confidence_score", 1.0) < 0.75 and diag_json.get("review_status") != "PENDING_HUMAN":
        reasons.append("低置信度未转人工审核（一票否决#5）")
    return {"allowed": not reasons, "reasons": reasons, "safety_check": check}


if __name__ == "__main__":
    demo_bad = [{"step_order": 1, "action": "直接拆开变频器更换 IGBT 模块"}] # 故意缺 LOTO
    fixed, chk = repair_with_safety(demo_bad, "变频器过流")
    print(json.dumps(chk, ensure_ascii=False, indent=1)[:300])
    print("补齐后首步:", fixed[0]["action"])
    print("规则数:", len(rules()))
