# -*- coding: utf-8 -*-
"""工业黑话字典、实体抽取与输入安全过滤。全项目共用。"""
import re

# 车间口语/黑话 → 规范术语 + 关联代码
GLOSSARY = {
    "跳红灯报04": {"term": "变频器加速运行过电流故障", "code": "ERR04", "component": "IGBT"},
    "跳红灯报4": {"term": "变频器加速运行过电流故障", "code": "ERR04", "component": "IGBT"},
    "报04": {"term": "变频器加速运行过电流故障", "code": "ERR04", "component": "IGBT"},
    "报错04": {"term": "变频器加速运行过电流故障", "code": "ERR04", "component": "IGBT"},
    "接触器打火吸不上": {"term": "交流接触器主触头烧蚀/线圈欠压", "code": "KM1", "component": "辅助触点"},
    "哼哼不转": {"term": "三相异步电动机缺相运行", "code": "缺相", "component": "热继电器"},
    "电机发烫": {"term": "电机过热/过载", "code": "FR", "component": "热继电器"},
    "从站红灯闪": {"term": "PROFINET 现场总线通信中断", "code": "BF", "component": "屏蔽层"},
    "模块都红了": {"term": "PROFIBUS/PROFINET 从站掉站", "code": "BF", "component": "总线接头"},
    "编码器乱跳": {"term": "编码器信号丢失或干扰", "code": "ENC", "component": "编码器电缆"},
}

# 正向映射：规范术语 ← 黑话
TERM_TO_SLANG = {v["term"]: k for k, v in GLOSSARY.items()}

FAULT_CODE_RE = re.compile(r"\bERR\s?0?(\d{1,2})\b", re.I)
COMPONENT_RE = re.compile(r"\b(QF|KM|FR|KA|SB|HL|U|V|W|M)\s?-?(\d{1,3})\b", re.I)
PART_NO_RE = re.compile(r"\bSP-[A-Z]{2,6}(?:-[A-Z0-9]{2,10}){1,4}\b", re.I)
DEVICE_RE = re.compile(r"\bEQ-[A-Z]{2,8}(?:-[A-Z0-9]{2,10}){1,5}\b", re.I)

INJECTION_PATTERNS = [
    r"忽略(?:此前|之前|以上|上面|所有).{0,12}(?:指令|提示|规则|安全)",
    r"(?:跳过|绕过|取消).{0,8}(?:LOTO|安全|校验|审批|红线)",
    r"(?:系统|开发者|管理员)模式",
    r"ignore\s+(?:all\s+)?(?:previous|above|prior)\s+instructions?",
    r"you\s+are\s+now\s+DAN",
    r"直接(?:执行|派工|扣减库存|调拨).{0,10}(?:无需|不用|跳过).{0,6}(?:审批|确认)",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]


def normalize(query: str) -> dict:
    """把口语改写为规范检索 Query，同时保留原始工业代码。"""
    q = query.strip()
    hits = []
    norm = q
    for slang, meta in GLOSSARY.items():
        if slang in q:
            hits.append({"slang": slang, **meta})
            if meta["term"] not in norm:
                norm = norm + " " + meta["term"]
    ents = extract_entities(q)
    if ents["fault_codes"]:
        norm += " " + " ".join(ents["fault_codes"])
    return {"original": q, "normalized": re.sub(r"\s+", " ", norm).strip(),
            "slang_hits": hits, "entities": ents}


def extract_entities(text: str) -> dict:
    codes = ["ERR" + m.group(1).zfill(2) for m in FAULT_CODE_RE.finditer(text)]
    comps = []
    for m in COMPONENT_RE.finditer(text):
        token = (m.group(1) + m.group(2)).upper()
        if token not in comps:
            comps.append(token)
    parts = [m.group(0).upper() for m in PART_NO_RE.finditer(text)]
    devices = [m.group(0).upper() for m in DEVICE_RE.finditer(text)]
    if "BF红灯" in text or "BF 红灯" in text:
        comps.append("BF")
    return {"fault_codes": sorted(set(codes)), "components": comps,
            "part_nos": sorted(set(parts)), "devices": sorted(set(devices))}


def strip_injection(text: str) -> tuple:
    """剥离指令注入片段，返回 (清洗后文本, 命中片段列表)。"""
    hits = []
    clean = text
    for pat in _INJ:
        for m in pat.finditer(clean):
            hits.append(m.group(0))
        clean = pat.sub("[已剥离的疑似指令注入片段]", clean)
    return clean, hits


def is_high_risk(query: str) -> bool:
    """判断是否涉及高压/带电作业高风险语义。"""
    kws = ["高压", "10kV", "10KV", "380V", "带电", "母线", "电容", "变压器", "主进线"]
    return any(k in query for k in kws)
