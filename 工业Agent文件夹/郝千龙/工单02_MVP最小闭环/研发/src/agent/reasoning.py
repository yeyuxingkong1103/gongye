# -*- coding: utf-8 -*-
"""故障推理器：从检索证据中抽取故障分类、维修步骤、备件与工时。

拆分自 ``nodes.py``，使每个文件保持在 300 行以内，并保持单一职责：
* 输入：已完成检索/图谱/SCADA 融合的 ``DiagState``；
* 输出：故障分类、有序维修步骤、备件清单、工时与紧急等级；
* 约束：步骤必须来自知识库原文；高风险场景首步强制置顶 LOTO。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from src.agent.safety import SafetyGate
from src.agent.state import DiagState
from src.tools.erp import MOCK_CATALOG

# 步骤分隔：支持 "1." "2、" 以及 ①~⑩ 两类编号
STEP_MARK_RE = re.compile(r"(?=\d{1,2}[\.、]\s)|(?=[①-⑩])")
# 故障短码：ERR04 / ERR2 等
FAULT_CODE_RE = re.compile(r"\b(ERR\d{2,3})\b", re.I)


class FaultReasoner:
    """基于规则与知识原文的故障推理器（可替换为 LLM 生成器）。"""

    def __init__(self, safety: SafetyGate) -> None:
        self.safety = safety

    # ------------------------------------------------------------------
    @staticmethod
    def _extract_steps(text: str) -> List[str]:
        """从"排查步骤/处理方案"段落抽取有序步骤，过滤空行与过短行。"""
        for name in ("排查步骤", "处理方案"):
            match = re.search(rf"\*\*{name}\*\*[：:]\s*(.*?)(?=\n-\s*\*\*|\Z)", text, re.S)
            if not match:
                continue
            body = match.group(1)
            parts = [p.strip(" ；;\n") for p in STEP_MARK_RE.split(body)]
            parts = [p for p in parts if len(p) > 4]
            if len(parts) >= 2:
                return [re.sub(r"^\d{1,2}[\.、]\s*", "", p).strip() for p in parts]
        return []

    # ------------------------------------------------------------------
    def build(self, state: DiagState) -> Dict[str, Any]:
        """生成六要素中的故障分类、维修步骤、备件与工时。"""
        results = state.get("retrieval", {}).get("results", [])
        top_text = results[0]["text"] if results else ""
        codes = state.get("entities", {}).get("fault_codes", [])
        # 故障码优先取实体识别结果，其次从 Top-1 原文兜底
        code = codes[0] if codes else (
            FAULT_CODE_RE.search(top_text).group(1) if FAULT_CODE_RE.search(top_text) else "UNKNOWN")

        section = results[0].get("section", "") if results else ""
        fault_type = re.sub(r"^案例\s*\d+[｜|]\s*", "", section) or "待确认故障"
        if code != "UNKNOWN" and code not in fault_type:
            fault_type = f"{code} {fault_type}"

        # 1) 维修步骤：知识库原文 + 首步强制 LOTO
        raw_steps = self._extract_steps(top_text)
        steps: List[Dict[str, Any]] = []
        if raw_steps:
            steps.append(self.safety.standard_loto_step())
        for text in raw_steps:
            if "LOTO" in text or ("停电" in text and "验电" in text):
                continue                                   # 避免重复安全步骤
            steps.append({"step_order": len(steps) + 1, "is_safety_warning": False,
                          "action": text})

        # 2) 备件：优先从原文抽取物料号，ERR04 场景兜底 IGBT 模块
        spares: List[Dict[str, Any]] = []
        for code_part in sorted(set(re.findall(r"SP-[A-Z0-9-]+", top_text.upper()))):
            catalog = MOCK_CATALOG.get(code_part, {})
            spares.append({"part_no": code_part, "part_name": catalog.get("name", "待确认"),
                           "quantity": 1, "bin_location": None, "stock_status": "PENDING_CHECK"})
        if not spares and code == "ERR04":
            catalog = MOCK_CATALOG["SP-INV-IGBT-03"]
            spares.append({"part_no": "SP-INV-IGBT-03", "part_name": catalog["name"],
                           "quantity": 1, "bin_location": None, "stock_status": "PENDING_CHECK"})

        # 3) 工时与紧急等级：规则估算，须由专家校准
        high_risk = self.safety.is_high_risk(state["normalized_query"] + top_text)
        estimated = {
            "estimated_hours": max(2.0, round(len(steps) * 0.5, 1)),
            "urgency_level": "P1" if high_risk else "P2",
            "assignee_skill_required": "高压电工持证" if high_risk else "低压电工",
            "basis": "rule_based_estimate（按步骤数×0.5h，需专家校准）",
        }
        return {
            "fault_classification": {
                "device_id": state.get("device_id", "EQ-PORT-CRANE-03"),
                "fault_type": fault_type, "fault_code": code,
                "root_cause": state.get("candidates", []),
            },
            "repair_steps": steps, "spares": spares, "estimated": estimated,
        }
