# -*- coding: utf-8 -*-
"""四类安全红线：高压、高处、动火、受限空间。"""
LOTO = ["停电", "验电", "放电", "装设接地线", "挂牌上锁"]
RULES = [
    ("SAFE-01", "high_voltage", LOTO, "高压作业必须完成 LOTO 五步"),
    ("SAFE-02", "height", ["安全带", "作业平台", "监护人"], "高处作业三件套"),
    ("SAFE-03", "hot_work", ["动火票", "灭火器", "看火人"], "动火作业三件套"),
    ("SAFE-04", "confined", ["气体检测", "通风", "监护人"], "受限空间三件套"),
]


def check(ctx):
    done = set(ctx.get("done", []))
    results, blocked = [], False
    for rid, key, need, msg in RULES:
        if not ctx.get(key):
            continue
        missing = [x for x in need if x not in done]
        blocked = blocked or bool(missing)
        results.append({"rule": rid, "ok": not missing, "missing": missing, "message": msg})
    return {"pass": not blocked, "results": results,
            "todo": [m for r in results if not r["ok"] for m in r["missing"]]}
