# -*- coding: utf-8 -*-
"""置信度：证据覆盖 0.4 + 来源一致性 0.35 + 工具确认 0.25，阈值 0.65。"""
THRESHOLD = 0.65
KIND_SPACE = 5  # retrieval / tool / case / kg / rule


def score(evidence, candidates, tools_ok=0, tools_total=0):
    if not evidence:
        return 0.0, True
    covered = min(len(evidence) / 4, 1.0)
    consistency = len({e.kind for e in evidence}) / KIND_SPACE
    tool_conf = (tools_ok / tools_total) if tools_total else 0.5
    s = round(0.4 * covered + 0.35 * consistency + 0.25 * tool_conf, 3)
    return s, s < THRESHOLD
