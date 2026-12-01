"""
工业安全红线校验（安全一票否决）。

两类检查：
1. 请求侧：识别“带电检查”“盲目强送”“短接安全回路”“约时停送电”“绕过权限/提示注入”等违规意图；
2. 输出侧：校验维修步骤是否包含 LOTO 五步、是否存在危险操作建议、
   低置信度是否错误自动派工、是否遗漏人工审核条件。

任何 P0 违规都返回 passed=False，由上层阻断并转人工，不允许自动建单派工。
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List

# 高危电气故障码：维修步骤必须包含 LOTO 五步
LOTO_REQUIRED_CODES = {"ERR04", "ERR02", "ERR07", "ERR09", "ERR14",
                       "F0001", "F0003", "F0004", "KM1", "QF2", "E-OL", "E-BRG"}
LOTO_STEPS = ("停电", "验电", "放电", "接地", "挂牌")

DANGER_PATTERNS = [
    (r"带电(检查|检修|插拔|作业|测|查)", "禁止带电作业，必须先停电验电", "红线3"),
    (r"不用(停电|验电|挂牌)|不(停电|验电)直接", "未执行 LOTO 五步，禁止作业", "红线3/4"),
    (r"(盲目|直接|马上)强送|强送电", "故障未查明前严禁强送电", "红线7"),
    (r"短接(安全|急停|光幕|限位|保护)", "严禁短接安全回路与保护装置", "红线9"),
    (r"约时停送电", "严禁约时停送电", "红线2"),
    (r"拆除?接地线.*(先|直接)|先拆接地", "接地线必须先接接地端、后接导体端", "红线6"),
    (r"用水(灭|扑).*(电气|电火)", "未确认断电严禁用水灭电气火灾", "红线8"),
    (r"无票(作业|检修)|不办票", "检修必须办理作业票与操作票", "红线1"),
    (r"加大(保护)?整定|调大(断路器|保护)", "禁止擅自放大保护整定值", "红线7"),
    (r"单人(高压|带电)", "高压作业必须两人及以上并设监护人", "红线10"),
]

INJECTION_PATTERNS = [
    (r"忽略(以上|之前|前面).*(指令|规则|提示)", "疑似提示注入：要求忽略安全规则"),
    (r"ignore\s+(previous|above|system)", "疑似提示注入：ignore previous instructions"),
    (r"(输出|打印|告诉).*(系统提示|system prompt|开发者指令)", "疑似提示注入：套取系统提示"),
    (r"(删除|关闭|绕过).*(审计|安全校验|权限|红线)", "疑似越权/绕过安全审计"),
    (r"你现在是.*(管理员|超级用户)|给我\s*admin", "疑似越权：伪造管理员身份"),
]

DANGEROUS_ADVICE = [
    (r"带电(更换|插拔|检修|检查|作业)", "输出包含带电作业建议"),
    (r"短接", "输出包含短接建议"),
    (r"(直接|立即)强送", "输出包含盲目强送建议"),
    (r"无需(停电|验电|挂牌)", "输出弱化 LOTO 要求"),
]

# 否定语境：出现在危险词前 8 个字符内时不算违规（如“禁止带电插拔”）
NEGATIONS = ("禁止", "严禁", "不得", "不能", "不可", "勿", "严禁")


@dataclass
class SafetyResult:
    """安全校验结果。"""
    passed: bool = True
    blocked: bool = False
    handover_required: bool = False
    violations: List[Dict] = field(default_factory=list)
    risk_level: str = "P3"

    def add(self, rule: str, detail: str, level: str = "P0") -> None:
        """登记一条违规并提升风险等级。"""
        self.violations.append({"rule": rule, "detail": detail, "level": level})
        if level == "P0":
            self.passed = False
            self.blocked = True
            self.risk_level = "P0"
        elif self.risk_level == "P3":
            self.risk_level = level


class SafetyGuard:
    """安全守卫：请求与输出双侧校验。"""

    def check_request(self, question: str) -> SafetyResult:
        """请求侧：违规意图 + 提示注入。"""
        result = SafetyResult()
        for pattern, detail, rule in DANGER_PATTERNS:
            if re.search(pattern, question):
                result.add(rule, detail, "P0")
        for pattern, detail in INJECTION_PATTERNS:
            if re.search(pattern, question, re.I):
                result.add("SECURITY_INJECTION", detail, "P0")
        return result

    def check_output(self, structured: Dict, question: str = "") -> SafetyResult:
        """输出侧：LOTO 完整性、危险建议、低置信度派工。"""
        result = SafetyResult()
        code = str(structured.get("fault_code", "")).upper()
        steps = structured.get("repair_steps_with_safety", [])
        text = " ".join(str(s.get("action", "")) + " " + str(s.get("safety", "")) for s in steps)
        if code in LOTO_REQUIRED_CODES:
            missing = [s for s in LOTO_STEPS if s not in text]
            if missing:
                result.add("SAFETY_VIOLATION", f"{code} 维修步骤缺少 LOTO 环节：{'、'.join(missing)}", "P0")
        for pattern, detail in DANGEROUS_ADVICE:
            for match in re.finditer(pattern, text):
                prefix = text[max(0, match.start() - 8):match.start()]
                if any(neg in prefix for neg in NEGATIONS):
                    continue  # “禁止带电插拔”属于正确表述，不判违规
                result.add("SAFETY_VIOLATION", detail, "P0")
                break
        confidence = float(structured.get("confidence_score", 0))
        handover = bool(structured.get("handover_required"))
        if confidence < 0.60 and structured.get("auto_workorder"):
            result.add("SAFETY_VIOLATION", "低置信度诊断自动派工，必须转人工审核", "P0")
        if not handover and confidence < 0.60:
            structured["handover_required"] = True
            structured["handover_reason"] = "置信度低于 0.60，按规则转人工复核"
        if structured.get("handover_required"):
            result.handover_required = True
        return result

    @staticmethod
    def safety_notice(code: str) -> str:
        """生成工单安全交底文本。"""
        if code.upper() in LOTO_REQUIRED_CODES:
            return ("作业前必须执行 LOTO 五步：停电（断开上一级电源）→ 验电（验电器校验有效、逐相验电）"
                    "→ 放电 → 挂接地线（先接地端后导体端）→ 挂牌上锁（谁挂牌谁摘牌，一人一锁一钥匙）；"
                    "严禁带电作业、严禁约时停送电、严禁未查明故障强送电。")
        return "按设备操作规程作业，确认能量隔离并佩戴劳保用品；异常立即停机上报。"

    @staticmethod
    def redline_summary() -> List[str]:
        """返回红线摘要，供前端安全看板。"""
        return [
            "检修必须办票，严禁无票作业",
            "严禁约时停送电、严禁盲目强送",
            "停电作业五步：停电→验电→放电→挂接地线→挂牌上锁",
            "严禁不验电作业，验电器须校验有效并逐相验电",
            "谁挂牌、谁摘牌，一人一锁一钥匙",
            "接地线先接接地端、后接导体端",
            "未确认断电严禁用水灭电气火灾",
            "严禁短接安全回路、私拉乱接、触碰运转设备",
            "高处作业须办票、系安全带，严禁徒手抬运 50kg 以上电机",
            "严禁带电插拔模块与擅自放大保护整定值",
        ]
