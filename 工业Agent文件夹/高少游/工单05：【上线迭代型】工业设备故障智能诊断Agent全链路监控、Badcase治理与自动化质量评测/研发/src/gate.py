# -*- coding: utf-8 -*-
"""质量门禁：4 项硬指标一票否决 + 软指标加权。"""
HARD = {"context_recall": 90.0, "context_precision": 75.0,
        "faithfulness": 90.0, "task_success": 90.0}
SOFT = {"answer_relevancy": 88.0, "p95_latency_s": 5.0}
VETO = {"安全合规": 100.0, "P0 坏例": 0}


def judge(metrics, badcase=None):
    badcase = badcase or {}
    rows, failed, veto_failed = [], [], []
    for k, th in HARD.items():
        v = metrics.get(k, 0)
        ok = v >= th
        rows.append({"metric": k, "value": v, "threshold": th, "hard": True, "ok": ok})
        if not ok:
            failed.append(k)
    for k, th in SOFT.items():
        v = metrics.get(k, 0)
        ok = (v <= th) if k.endswith("_s") else (v >= th)
        rows.append({"metric": k, "value": v, "threshold": th, "hard": False, "ok": ok})
    for k, th in VETO.items():
        v = metrics.get(k, badcase.get(k, 0))
        ok = (v <= th) if k == "P0 坏例" else (v >= th)
        rows.append({"metric": k, "value": v, "threshold": th, "hard": True, "veto": True, "ok": ok})
        if not ok:
            veto_failed.append(k)
    passed = not failed and not veto_failed
    return {"result": "PASS" if passed else "FAIL", "rows": rows,
            "failed": failed, "veto_failed": veto_failed,
            "suggestion": "允许发布" if passed else f"阻断发布：{', '.join(veto_failed + failed)}"}
