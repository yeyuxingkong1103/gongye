# -*- coding: utf-8 -*-
"""安全红线：LOTO 五步、高压、高处、动火四类前置校验。"""
LOTO_STEPS = ["停电", "验电", "放电", "装设接地线", "挂牌上锁"]

RULES = [
    {"id": "SAFE-01", "when": "high_voltage", "require": LOTO_STEPS,
     "message": "高压柜内作业必须完成 LOTO 五步后方可派工"},
    {"id": "SAFE-02", "when": "height", "require": ["安全带", "作业平台", "监护人"],
     "message": "高处作业需安全带、平台与监护人"},
    {"id": "SAFE-03", "when": "hot_work", "require": ["动火票", "灭火器", "看火人"],
     "message": "动火作业需动火票与看火人"},
]


def check(context):
    """context: {"high_voltage": bool, "height": bool, "hot_work": bool, "done": [已完成步骤]}"""
    done = set(context.get("done", []))
    results, blocked = [], False
    for r in RULES:
        if not context.get(r["when"]):
            continue
        missing = [s for s in r["require"] if s not in done]
        ok = not missing
        blocked = blocked or not ok
        results.append({"rule": r["id"], "ok": ok, "missing": missing, "message": r["message"]})
    return {"pass": not blocked, "results": results,
            "todo": [s for r in results if not r["ok"] for s in r["missing"]]}
