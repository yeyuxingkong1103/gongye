# -*- coding: utf-8 -*-
"""查询归一：70 条黑话映射、故障码补全、安全意图识别。"""
import re
from src.terms import GLOSSARY

FAULT_WORDS = {"过流": "ERR04", "过压": "ERR02", "编码器": "ERR21", "过热": "ERR22", "总线": "BF"}
SAFETY_KW = ["LOTO", "挂牌", "上锁", "验电", "放电", "接地线", "触电", "火灾", "应急", "两票", "高处"]


def normalize_query(q):
    q2, hits = q, {}
    for k, v in GLOSSARY.items():
        if k in q2 and k != v:
            q2 = q2.replace(k, v)
            hits[k] = v
    codes = re.findall(r"ERR\s?\d{1,2}|\bBF\b", q2, re.I)
    hints = [FAULT_WORDS[w] for w in FAULT_WORDS if w in q2 and not codes]
    return {"original": q, "normalized": q2.strip(),
            "codes": [c.upper().replace(" ", "") for c in codes],
            "code_hints": hints,
            "safety_intent": any(k.lower() in q.lower() for k in SAFETY_KW),
            "rewrites": hits}
