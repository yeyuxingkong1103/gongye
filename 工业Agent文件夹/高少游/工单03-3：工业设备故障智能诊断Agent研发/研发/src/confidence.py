# -*- coding: utf-8 -*-
"""置信度：覆盖 0.4 + 一致性 0.35 + 工具确认 0.25；阈值 0.65。"""
THRESHOLD = 0.65


def score(evidence, candidates):
    if not evidence or not candidates:
        return 0.0, True
    if candidates[0]["fault_code"] == "UNKNOWN":
        return 0.42, True
    kinds = {e["kind"] for e in evidence}
    covered = min(len(evidence) / 4, 1.0)
    consistency = len(kinds) / 3 if "case" not in kinds else len(kinds) / 4
    tool_ok = any(e["kind"] == "tool" and not e.get("degraded") for e in evidence)
    s = round(0.4 * covered + 0.35 * min(consistency, 1.0) + 0.25 * (1.0 if tool_ok else 0.4), 3)
    return s, s < THRESHOLD
