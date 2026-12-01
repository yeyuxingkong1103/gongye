"""
工单03-3 工业黑话与实体识别模块（NLU）。

工业现场的表达与标准术语差异很大，例如“跳红灯”“报04”“炸机”。
本模块负责：
1. 工业黑话归一化（把口语映射为标准术语，供检索与推理使用）；
2. 故障码、设备号、现象、备件等实体抽取；
3. 意图分类，为后续条件分支提供依据。
"""
import re
from typing import Dict, List

from app.data_loader import get_store


# 工业黑话映射表（可持续扩充，正式项目由 03-2 的工业词表提供）
BLACK_SLANG: Dict[str, str] = {
    "跳红灯": "故障报警灯亮",
    "红灯": "故障报警灯",
    "报04": "ERR04 加速运行过电流",
    "报4": "ERR04 加速运行过电流",
    "报07": "ERR07 减速运行过电流",
    "报09": "ERR09 母线欠压",
    "报14": "ERR14 IGBT 模块过热",
    "炸机": "功率模块击穿",
    "烧了": "器件烧毁",
    "没动作": "设备无法启动",
    "起不来": "设备无法启动",
    "启动不了": "设备无法启动",
    "开不起来": "设备无法启动",
    "跳闸": "保护跳闸",
    "柜子很烫": "变频器柜内温度过高",
    "烫手": "温度过高",
    "异音": "异常噪声",
}

# 意图关键词（顺序即优先级）
INTENT_RULES = [
    ("spare", ["备件", "库存", "换什么", "有没有货", "调拨"]),
    ("procedure", ["怎么修", "维修步骤", "如何处理", "处置流程", "作业指导"]),
    ("parameter", ["参数", "阈值", "整定值", "设置多少", "标准值"]),
    ("diagnosis", ["报", "故障", "报警", "跳闸", "启动不了", "无法启动", "原因", "分析"]),
]

# 故障码正则：ERR04 / F0001 / 报04 / 04报警
CODE_PATTERNS = [
    # 不使用 \b：中文字符在 Unicode 下也属于 \w，会导致“报ERR04”无法匹配
    re.compile(r"(?<![A-Za-z0-9])ERR\s*0*(\d{1,3})(?!\d)", re.I),
    re.compile(r"(?<![A-Za-z0-9])F0*(\d{1,4})(?!\d)", re.I),
    re.compile(r"(?:红灯|报警|故障|代码|故障码)\s*[:：]?\s*0*(\d{1,3})"),
    re.compile(r"报\s*0*(\d{1,3})"),
    re.compile(r"(\d{1,3})\s*(?:报警|故障)"),
    re.compile(r"(?:代码|故障码)\s*[:：]?\s*0*(\d{1,3})"),
]

# 设备号正则
DEVICE_PATTERN = re.compile(r"(?<![A-Za-z0-9])(EQ-[A-Z0-9\-]+|EJ\d-[A-Z0-9\-]+)(?![A-Za-z0-9])", re.I)


class IndustrialNLU:
    """工业自然语言理解器：规则优先，保证离线可解释；在线可替换为模型 NLU。"""

    def __init__(self):
        self.store = get_store()

    def normalize(self, query: str) -> str:
        """黑话归一化：在原句后追加标准术语，保留原句避免语义丢失。"""
        expanded = [query]
        for slang, standard in BLACK_SLANG.items():
            if slang in query and standard not in query:
                expanded.append(standard)
        return "；".join(expanded)

    def extract_fault_code(self, query: str) -> str:
        """抽取故障码；仅数字时按设备类型补全前缀。"""
        upper = query.upper()
        device_id = self.extract_device_id(query)
        for pattern in CODE_PATTERNS:
            match = pattern.search(upper)
            if not match:
                continue
            raw = match.group(1)
            if "ERR" in match.group(0).upper():
                return f"ERR{int(raw):02d}"
            if match.group(0).upper().startswith("F"):
                return f"F{int(raw):04d}"
            # 纯数字：港口门机按 ERR 前缀，二车间变频器按 F 前缀
            if device_id.startswith("EJ2-A01-F"):
                return f"F{int(raw):04d}"
            if device_id.startswith("EQ-PORT"):
                return f"ERR{int(raw):02d}"
        # 无显式编号时用现象推断
        if "过流" in query or "过电流" in query:
            return "ERR04" if not device_id.startswith("EJ2") else "F0001"
        if "过热" in query or "高温" in query or "很烫" in query:
            return "ERR14" if not device_id.startswith("EJ2") else "F0004"
        if "欠压" in query:
            return "ERR09" if not device_id.startswith("EJ2") else "F0003"
        if "轴承" in query:
            return "E-BRG"
        if "过载" in query:
            return "E-OL"
        if "igbt" in query.lower() and any(word in query for word in ["坏", "烧", "击穿"]):
            return "ERR04" if not device_id.startswith("EJ2") else "F0001"
        return "UNKNOWN"

    def extract_device_id(self, query: str) -> str:
        """抽取设备号；无法抽取时按语义线索匹配默认设备。"""
        match = DEVICE_PATTERN.search(query)
        if match:
            return match.group(1).upper()
        return self.store.find_device_by_text(query)

    def extract_symptoms(self, query: str) -> List[str]:
        """抽取故障现象关键词，用于证据融合与根因匹配。"""
        keywords = ["无法启动", "跳闸", "过流", "过热", "欠压", "异音", "振动", "冒烟",
                    "焦味", "温度高", "卡阻", "抱闸", "红灯", "报警"]
        return [kw for kw in keywords if kw in query]

    def classify_intent(self, query: str) -> str:
        """意图分类：诊断/步骤/参数/备件/闲聊。"""
        for intent, words in INTENT_RULES:
            if any(word in query for word in words):
                return intent
        return "chat"

    def parse(self, query: str) -> Dict:
        """一次性输出结构化理解结果，写入 Agent State。"""
        normalized = self.normalize(query)
        device_id = self.extract_device_id(query)
        fault_code = self.extract_fault_code(query)
        intent = self.classify_intent(query)
        # 已识别出具体故障码/故障类型时，强制归为诊断意图，避免“能不能判断”这类问法被误判为闲聊
        if fault_code != "UNKNOWN" and intent == "chat":
            intent = "diagnosis"
        return {
            "raw_query": query,
            "normalized_query": normalized,
            "device_id": device_id,
            "fault_code": fault_code,
            "symptoms": self.extract_symptoms(query),
            "intent": intent,
        }


def get_nlu() -> IndustrialNLU:
    """获取 NLU 实例。"""
    return IndustrialNLU()
