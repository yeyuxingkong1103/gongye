# -*- coding: utf-8 -*-
"""诊断摘要拼装：把 Top-3 证据、图谱五元组与安全要求组织成可读回答。

只做"证据拼接 + 模板化归纳"，不生成未经检索支持的内容；每条依据均带来源。
"""
from __future__ import annotations

from typing import Dict, List

SAFETY_DEFAULT = "必须执行 LOTO 停电→验电→放电→挂接地线→挂牌上锁五步后再作业。"


class EvidenceAnswerBuilder:
    """证据摘要构建器：仅拼接检索和图谱已提供的依据，不推断未证实结论。"""

    @staticmethod
    def build_answer(rewrite: Dict, hits: List[Dict], graph: Dict | None,
                     graph_applied: bool = False) -> Dict:
        entities = rewrite.get("entities", {})
        codes = entities.get("fault_codes") or []
        components = entities.get("components") or []
        lines: List[str] = []

        identify = "识别结果："
        if entities.get("device_type"):
            identify += f"设备={entities['device_type']}；"
        if codes:
            identify += f"故障代码={'、'.join(codes)}；"
        if components:
            identify += f"部件={'、'.join(components[:5])}；"
        if entities.get("device_models"):
            identify += f"型号={'、'.join(entities['device_models'])}；"
        lines.append(identify.rstrip("；") + "。")

        if hits:
            top = hits[0]
            snippet = (top.get("text") or "").replace("\n", " ")[:220]
            lines.append(f"首要依据：《{top.get('section') or '未标注章节'}》"
                         f"（{top.get('source', '未知来源')}）：{snippet}")
        if len(hits) > 1:
            refs = "；".join(f"{h.get('section', '')}({h.get('source', '')})" for h in hits[1:3])
            lines.append(f"补充依据：{refs}。")

        safety_steps: List[str] = []
        if graph_applied and graph and graph.get("found"):
            for facts in graph.get("facts", []):
                cause = facts["causes"][0]["name"] if facts.get("causes") else ""
                spare = facts["spares"][0]["part_no"] if facts.get("spares") else ""
                title = facts.get("title") or facts.get("fault_code")
                if cause:
                    lines.append(f"图谱推理（{title}）：根因候选「{cause}」" +
                                 (f"，所需备件 {spare}" if spare else "") + "。")
                for rule in facts.get("safety", [])[:1]:
                    safety_steps.append(rule.get("name", ""))
        safety_text = "；".join(dict.fromkeys([s for s in safety_steps if s])) or SAFETY_DEFAULT
        lines.append(f"安全要求：{safety_text}")

        return {"text": "\n".join(lines), "safety": safety_text,
                "evidence_count": len(hits), "graph_used": bool(graph_applied)}


build_answer = EvidenceAnswerBuilder.build_answer
