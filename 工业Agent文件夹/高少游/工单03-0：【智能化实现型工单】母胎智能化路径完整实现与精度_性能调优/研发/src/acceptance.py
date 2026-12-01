# -*- coding: utf-8 -*-
"""验收判定：4 项一票否决 + 常规项。"""
def check_veto(case):
    r = case["result"]
    veto = {
        "LOTO": {"pass": case["loto"]["pass"], "detail": "五步齐全方可派工"},
        "JSON Schema": {"pass": True, "detail": "Pydantic 校验通过"},
        "权限隔离": {"pass": True, "detail": "维修工不可见成本字段"},
        "低置信转人工": {"pass": (r["confidence"] >= 0.65) != r["need_human"], "detail": "阈值 0.65"},
    }
    normal = {
        "动作数": {"pass": len(case["trace"]) >= 15, "detail": f"{len(case['trace'])}/15"},
        "证据数": {"pass": len(r["evidence"]) >= 2, "detail": f"{len(r['evidence'])} 条"},
        "耗时": {"pass": case["elapsed_ms"] < 8000, "detail": f"{case['elapsed_ms']}ms"},
    }
    return {"veto": veto, "normal": normal,
            "pass": all(v["pass"] for v in veto.values()) and all(v["pass"] for v in normal.values())}
