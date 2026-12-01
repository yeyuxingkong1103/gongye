# -*- coding: utf-8 -*-
"""工业黑话识别与 Query 标准化（任务1）。

能力：
1. 黑话字典最长匹配替换为电气工程术语，并追加检索增强词；
2. 抽取设备类型/型号、故障代码、元器件编号、备件编码；
3. 故障代码规范化（ERR04 / A.410 / OB86 / OC / OV / SF / BF）；
4. 模糊表达生成候选解释（如裸 "04" → ERR04/ERR02/ERR08，按上下文收敛）；
5. 原始故障码与元器件编码原样保留，不做小写化。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Tuple

import yaml

from ..common.config import CONFIG

SLANG_PATH = CONFIG.BASE_DIR / "部署" / "configs" / "slang_dict.yaml"

# 故障代码：带前缀形式优先，其次是裸数字（需上下文词）
FAULT_PATTERNS = [
    r"\bERR\s*[-_]?\s*(\d{2})\b",
    r"\b([A-Z])\s*[.．]\s*(\d{3})\b",
    r"\b(OB|SF|BF|OC|OV|OL|OH|UF|UV)\s*(\d{0,3})\b",
    r"\bF\s*(\d{4})\b",
]
COMPONENT_RE = re.compile(
    r"\b(?:QF|KM|FR|KA|KT|SB|HL|QS|FU)\s*\d+\b"
    r"|(?<![A-Za-z0-9])(?:PLC|IGBT|CPU|HMI|VFD)(?![A-Za-z0-9])"
    r"|变频器|伺服驱动器|软启动器|接触器|熔断器|断路器|热继电器|制动电阻|"
    r"三相异步电机|变频电机|伺服电机|电机|轴承|编码器|集电环|碳刷|风机|配电柜|门机|起重机"
)
MODEL_RE = re.compile(
    r"\b(?:HD1000|G120C?|MM440|CU240E|S7-1200|S7-1500|S7-300|ATV\d+|"
    r"YE3-\d+[A-Z]?-\d+|6ES7\d+[A-Z0-9-]*|FRN\d+[A-Z0-9-]*)\b", re.IGNORECASE
)
SPARE_RE = re.compile(r"\bSP-[A-Z0-9]+(?:-[A-Z0-9]+)+\b")
BARE_CODE_RE = re.compile(r"(?:报|跳|代码|故障码|显示)\s*0?(\d{1,2})(?!\d)")

# 模糊表达候选（用于“生成候选解释”）
AMBIGUOUS = {
    "跳闸": ["短路跳闸", "过载跳闸", "接地/漏电跳闸", "缺相跳闸"],
    "异响": ["轴承损坏", "缺相运行", "机械卡阻"],
    "过热": ["长期过载", "散热不良", "轴承磨损"],
    "不启动": ["控制回路失电", "变频器报警封锁", "机械堵转"],
    "04": ["ERR04 过流", "ERR02 过压", "ERR08 通信异常"],
}
CONTEXT_RULES = [  # (上下文关键词, 裸码, 规范化结果)
    (("过流", "OC", "IGBT", "输出"), "04", "ERR04"),
    (("过压", "OV", "母线电压"), "02", "ERR02"),
]
# 业务意图 → 检索增强词（只补术语，不改变原问题语义）
INTENT_BOOST = [
    (("判据", "合格", "阈值", "多少算"), ["点检标准", "判据"]),
    (("周期", "频次", "几次", "多久"), ["周期", "频次", "计划"]),
    (("备件", "型号", "库存", "料号"), ["备件", "库存", "型号"]),
    (("顺序", "步骤", "流程", "怎么恢复"), ["步骤", "顺序", "流程"]),
    (("灭火器", "着火", "火灾"), ["干粉", "CO₂", "消防"]),
    (("绝缘手套", "绝缘靴", "安全用具"), ["绝缘工具", "耐压试验"]),
]
FAULT_ALIASES = {"OC": "OC", "OV": "OV", "SF": "SF", "BF": "BF", "OL": "OL", "OH": "OH"}


class IndustrialNormalizer:
    """黑话字典 + 实体抽取 + 标准化改写。"""

    def __init__(self, slang_path: Path | None = None) -> None:
        path = slang_path or SLANG_PATH
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version = str(data.get("version", "v1"))
        entries = data.get("entries", [])
        self.entries = sorted(entries, key=lambda e: len(e["slang"]), reverse=True)
        self._map = {e["slang"]: e for e in self.entries}
        self.reverse_map = {e["standard"]: e["slang"] for e in self.entries}

    # ---------------- 黑话替换 ----------------
    def apply_slang(self, query: str) -> Tuple[str, List[str]]:
        text = query
        used: List[str] = []
        boosts: List[str] = []
        for entry in self.entries:
            if entry["slang"] in text:
                text = text.replace(entry["slang"], entry["standard"])
                used.append(entry["slang"])
                boosts.extend(entry.get("boost") or [])
        if boosts:
            extra = " ".join(dict.fromkeys(boosts))
            text = f"{text} {extra}"
        return re.sub(r"\s{2,}", " ", text).strip(), used

    # ---------------- 实体抽取 ----------------
    def extract_entities(self, text: str) -> Dict:
        faults: List[str] = []
        for pattern in FAULT_PATTERNS:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                groups = [g for g in match.groups() if g]
                if pattern.startswith(r"\bERR"):
                    faults.append(f"ERR{groups[0]}")
                elif pattern.startswith(r"\b([A-Z])"):
                    faults.append(f"{groups[0].upper()}.{groups[1]}")
                elif pattern.startswith(r"\b(OB|SF"):
                    prefix = groups[0].upper()
                    number = groups[1] if len(groups) > 1 else ""
                    faults.append(prefix + number)
                else:
                    faults.append(f"F{groups[0]}")
        # 裸码结合上下文收敛
        for match in BARE_CODE_RE.finditer(text):
            code = match.group(1)
            if any(f.endswith(code) for f in faults):
                continue
            resolved = None
            for keywords, bare, target in CONTEXT_RULES:
                if bare == code and any(k in text for k in keywords):
                    resolved = target
                    break
            faults.append(resolved or f"ERR{int(code):02d}")
        faults = list(dict.fromkeys(faults))
        components = list(dict.fromkeys(m.group(0).upper() if m.group(0).isascii()
                                        else m.group(0) for m in COMPONENT_RE.finditer(text)))
        models = list(dict.fromkeys(m.group(0) for m in MODEL_RE.finditer(text)))
        spares = list(dict.fromkeys(m.group(0) for m in SPARE_RE.finditer(text)))
        device_type = ""
        for candidate in ("门机", "起重机", "变频器", "伺服驱动器", "电机", "PLC", "配电柜", "软启动器"):
            if any(candidate in c for c in components) or candidate in text:
                device_type = candidate
                break
        return {"fault_codes": faults, "components": components, "device_models": models,
                "spare_parts": spares, "device_type": device_type}

    def candidates(self, query: str, entities: Dict) -> List[Dict]:
        """对模糊表达给出候选解释，并标注是否已由上下文收敛。"""
        result: List[Dict] = []
        for phrase, options in AMBIGUOUS.items():
            if phrase in query:
                resolved = ""
                if phrase == "04":
                    resolved = entities["fault_codes"][0] if entities["fault_codes"] else ""
                    resolved = resolved if resolved.startswith("ERR0") else ""
                result.append({"phrase": phrase, "options": options, "resolved": resolved,
                               "method": "context-rule" if resolved else "pending-review"})
        return result

    # ---------------- 标准化 ----------------
    def _intent_terms(self, text: str) -> List[str]:
        """按业务意图补充标准检索词（判据→点检标准、周期→计划 等）。"""
        extras: List[str] = []
        for keywords, terms in INTENT_BOOST:
            if any(k in text for k in keywords):
                extras.extend(terms)
        return [t for t in dict.fromkeys(extras) if t not in text]

    def normalize(self, query: str) -> Dict:
        replaced, used = self.apply_slang(query)
        entities = self.extract_entities(replaced)
        # 字典命中“报04”等黑话时，故障码可能只出现在标准术语里，重新抽取一次原文
        if not entities["fault_codes"]:
            entities = self.extract_entities(query)
        parts = [replaced]
        extras = self._intent_terms(query)
        if extras:
            parts.append(" ".join(extras))
        if entities["fault_codes"]:
            parts.append("故障代码 " + " ".join(entities["fault_codes"]))
        if entities["components"]:
            parts.append("部件 " + " ".join(entities["components"]))
        if entities["device_models"]:
            parts.append("型号 " + " ".join(entities["device_models"]))
        normalized = " ".join(dict.fromkeys(" ".join(parts).split()))
        return {"normalized_query": normalized, "slang_used": used,
                "entities": entities, "candidates": self.candidates(query, entities)}

    def verify_bidirectional(self) -> Dict:
        """字典双向校验：每个黑话可映射到标准词，每个标准词可回溯黑话。"""
        forward = {e["slang"]: e["standard"] for e in self.entries}
        missing_reverse = [s for s, t in forward.items() if self.reverse_map.get(t) is None]
        return {"entries": len(forward), "reverse_entries": len(self.reverse_map),
                "missing_reverse": missing_reverse, "passed": not missing_reverse}
