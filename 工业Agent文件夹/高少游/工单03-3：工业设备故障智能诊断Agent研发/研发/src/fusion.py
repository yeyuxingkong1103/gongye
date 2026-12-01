# -*- coding: utf-8 -*-
"""证据融合：检索 0.5 + 工具 0.3 + 案例先验 0.2；显式故障码作为先验加权，冲突取质量码高者。"""
def fuse(evidence, fault_codes=None):
    score = {"ERR04": 0.0, "ERR02": 0.0, "ERR21": 0.0, "ERR22": 0.0, "BF": 0.0}
    weights = {"retrieval": 0.5, "tool": 0.3, "case": 0.2, "kg": 0.2}
    for e in evidence:
        w = weights.get(e["kind"], 0.2)
        text = e["content"]
        for code in score:
            if code in text:
                score[code] += w * e["score"]
    for code in (fault_codes or []):
        if code in score:
            score[code] += 0.30
    total = sum(score.values()) or 1.0
    ranked = sorted(score.items(), key=lambda kv: -kv[1])[:3]
    causes = {"ERR04": ["IGBT 模块击穿", "驱动板供电异常", "电机绝缘下降"],
              "ERR02": ["减速时间过短", "制动电阻开路"],
              "ERR21": ["编码器电缆屏蔽失效", "联轴器松动"],
              "ERR22": ["风扇堵转", "散热风道积尘"],
              "BF": ["终端电阻缺失", "屏蔽接地不良"]}
    out = []
    for i, (code, s) in enumerate(ranked):
        if s <= 0:
            continue
        out.append({"fault_code": code, "cause": causes[code][i % len(causes[code])],
                    "confidence": round(s / total, 3)})
    return out or [{"fault_code": "UNKNOWN", "cause": "证据不足", "confidence": 0.2}]
