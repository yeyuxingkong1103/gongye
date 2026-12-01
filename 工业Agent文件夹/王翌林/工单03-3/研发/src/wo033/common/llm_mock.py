# -*- coding: utf-8 -*-
"""离线确定性 MockLLM：只做"证据组织"，不做"编造"。

从 ``common/llm.py`` 拆出，保证单文件不超过 300 行。MockLLM 依据检索切片、
Neo4j 图谱事实、SCADA 测点与安全规则，拼装六字段诊断 JSON；所有输出带
``llm_backend=mock``，便于验收时区分真实模型结果。
"""
from __future__ import annotations

import json
import re
import time
from typing import Dict, List, Optional

from .config import CONFIG
from .utils import count_tokens, sha1_text, truncate


def _split_steps(text: str) -> List[str]:
    """把一段措施文本拆成可执行的单步动作（去掉序号、加粗等噪声）。"""
    rows: List[str] = []
    for line in re.split(r"[\n；;]+", text or ""):
        line = re.sub(r"^[\-\*\d\.\s、]+", "", line).strip()
        line = line.replace("**", "")
        if len(line) >= 6:
            rows.append(line[:180])
    return rows


class MockLLM:
    """确定性规则生成器：模拟 LLM 的"组织证据"能力，不模拟其"编造"能力。"""

    name = "mock"
    SAFETY_STEP = (
        "执行停电→验电→放电→挂接地线→挂牌上锁（一人一锁一钥匙，谁挂牌谁摘牌），"
        "断开上一级电源并办理检修作业票/操作票；接地线先接接地端、后接导体端（拆除顺序相反）；"
        "变频器/高压作业须等待母线电容放电15分钟、实测残压<36V后方可开盖，"
        "且由持高压电工证人员执行；高处（>2m）作业须办高处作业票并系安全带。"
    )

    def generate(self, context: Dict, prompt: str = "",
                 schema: Optional[Dict] = None):
        from .llm import LLMResponse  # 延迟导入，避免循环依赖

        started = time.perf_counter()
        draft = self._draft(context)
        text = json.dumps(draft, ensure_ascii=False)
        input_tokens = count_tokens(prompt) if prompt else count_tokens(
            json.dumps(context, ensure_ascii=False, default=str))
        output_tokens = count_tokens(text)
        latency = round((time.perf_counter() - started) * 1000, 2)
        return LLMResponse(data=draft, text=text, input_tokens=input_tokens,
                           output_tokens=output_tokens, model=CONFIG.LLM_MODEL,
                           backend="mock", guided=False, calls=1, latency_ms=latency,
                           meta={"prompt_sha1": sha1_text(prompt) if prompt else "",
                                 "deterministic": True})

    # ---------------- 证据组织 ----------------
    def _draft(self, ctx: Dict) -> Dict:
        entities = ctx.get("entities") or {}
        graph = ctx.get("graph") or {}
        scada = ctx.get("scada") or {}
        hits = ctx.get("hits") or []
        confidence = ctx.get("confidence") or {}
        safety = ctx.get("safety") or {}
        device_id = ctx.get("device_id") or "EQ-PORT-CRANE-03"
        code = str(entities.get("fault_code") or (entities.get("fault_codes") or [""])[0] or "")
        if not code:
            code = self._code_from_hits(hits)
        if code and (graph.get("facts") or []):
            matched = [f for f in graph["facts"]
                       if str(f.get("fault_code", "")).upper() == code.upper()]
            if matched:
                graph = {**graph, "facts": matched, "faults": [code]}
        fault_type = self._fault_type(ctx, graph, hits)
        causes = self._root_causes(ctx, graph, hits)
        steps = self._repair_steps(ctx, graph, hits, safety)
        spares = self._spares(ctx, graph, hits)
        evidence = self._evidence(ctx, graph, scada, hits)
        urgency = self._urgency(ctx, safety)
        hours = round(min(8.0, 1.5 + (1.0 if safety.get("high_risk") else 0.0)
                          + (0.5 if spares else 0.0) + (0.5 if len(steps) > 5 else 0.0)), 1)
        return {
            "fault_classification": {
                "device_id": device_id,
                "fault_type": fault_type,
                "fault_code": code,
                "root_cause": causes,
            },
            "confidence_score": float(confidence.get("score", 0.5)),
            "evidence_sources": evidence,
            "repair_steps_with_safety": steps,
            "required_spares": spares,
            "estimated_hours_and_level": {
                "estimated_hours": hours,
                "urgency_level": urgency,
                "assignee_skill_required": ("持高压电工证 + 具备变频器/IGBT 更换经验的电气维修人员"
                                            if safety.get("high_risk")
                                            else "符合对应作业资质的电气维修人员"),
            },
        }

    @staticmethod
    def _code_from_hits(hits: List[Dict]) -> str:
        for hit in hits:
            match = re.search(r"\b(ERR\d{2,}|OC|SF|OL|OH|UV)\b", (hit.get("text") or "").upper())
            if match:
                return match.group(1)
        return ""

    @staticmethod
    def _fault_type(ctx: Dict, graph: Dict, hits: List[Dict]) -> str:
        facts = (graph.get("facts") or [])
        if facts and facts[0].get("title"):
            return str(facts[0]["title"])
        if hits:
            section = hits[0].get("section") or ""
            source = hits[0].get("source") or ""
            if section:
                return f"{section}（依据 {source}）"
        entities = ctx.get("entities") or {}
        return f"{entities.get('device_type') or '设备'}异常（待现场确认）"

    def _root_causes(self, ctx: Dict, graph: Dict, hits: List[Dict]) -> List[Dict]:
        candidates = []
        for item in (ctx.get("fused") or {}).get("candidate_causes", [])[:5]:
            candidates.append({
                "candidate": str(item.get("candidate", ""))[:120],
                "status": item.get("status", "待检测确认"),
                "support": [truncate(s, 100) for s in (item.get("support") or [])][:4],
                "confidence": round(float(item.get("confidence", 0.4)), 3),
            })
        if candidates:
            return candidates
        for facts in graph.get("facts") or []:
            for cause in facts.get("causes", [])[:4]:
                candidates.append({"candidate": cause.get("name", "")[:120],
                                   "status": "待验证", "support": [cause.get("evidence", "")],
                                   "confidence": 0.3})
        if candidates:
            return candidates
        # 从 Top-3 切片提取"原因/导致/由于"句，仅作候选
        for hit in hits[:3]:
            for sent in re.split(r"[。；\n]", hit.get("text") or ""):
                if any(k in sent for k in ("原因", "导致", "由于", "可能")) and len(sent) > 8:
                    candidates.append({"candidate": sent.strip()[:120], "status": "待验证",
                                       "support": [f"{hit.get('source')} {hit.get('section')}"],
                                       "confidence": 0.25})
                    break
        return candidates[:4] or [{"candidate": "现场证据不足，需补充检测", "status": "待验证",
                                   "support": [], "confidence": 0.2}]

    def _repair_steps(self, ctx: Dict, graph: Dict, hits: List[Dict],
                      safety: Dict) -> List[Dict]:
        steps: List[Dict] = [{"action": self.SAFETY_STEP, "is_safety_warning": True,
                              "rule_ids": ["RED-01", "RED-03", "RED-04", "RED-05", "RED-06"]}]
        query = ctx.get("query") or ""
        if any(k in query for k in ("冒烟", "起火", "着火", "火灾", "焦味")):
            steps.append({"action": "未确认断电前严禁用水灭火，使用干粉/CO2灭火器并疏散人员；"
                                     "严禁盲目强送，待保护动作与故障点查明后再恢复。",
                          "is_safety_warning": True, "rule_ids": ["RED-07", "RED-08"]})
        if safety.get("high_risk"):
            steps.append({"action": "高风险作业：由主管审批后实施，设专人监护并核对作业票、"
                                     "高压电工证与验电器试验有效期。",
                          "is_safety_warning": True, "rule_ids": ["RED-01", "RED-04", "RED-10"]})
        for facts in graph.get("facts") or []:
            for measure in facts.get("measures", [])[:3]:
                for line in _split_steps(measure.get("name", "")):
                    steps.append({"action": line, "is_safety_warning": False, "rule_ids": []})
        keywords = ("检查", "测量", "紧固", "更换", "清理", "复位", "确认", "测试", "校验", "绝缘")
        for hit in hits[:3]:
            for line in _split_steps(hit.get("text") or ""):
                if any(k in line for k in keywords) and "安全" not in line:
                    steps.append({"action": line, "is_safety_warning": False, "rule_ids": []})
        # 去重并保持顺序
        seen, unique = set(), []
        for step in steps:
            key = re.sub(r"\s+", "", step["action"])[:60]
            if key and key not in seen:
                seen.add(key)
                unique.append(step)
        return unique[:8]

    def _spares(self, ctx: Dict, graph: Dict, hits: List[Dict]) -> List[Dict]:
        parts: List[Dict] = []
        # 1) 工单元数据中的设备/元件型号（现场铭牌，可直接作为候选备件）
        pattern = re.compile(r"\b(?:SP-[A-Z0-9\-]{3,}|YE3-[A-Z0-9\-]+|YE2-[A-Z0-9\-]+|"
                             r"LC1D[A-Z0-9]+|S7-[A-Z0-9\-]+|MR-JE-[A-Z0-9\-]+|"
                             r"HG-KN[A-Z0-9\-]+|E6B2-[A-Z0-9\-]+|FR-[A-Z0-9\-]+)\b")
        for model in (ctx.get("entities") or {}).get("device_models") or []:
            for part in pattern.findall(str(model).upper()):
                parts.append({"part_no": part, "quantity": 1, "stock_status": "PENDING_CHECK"})
        # 2) 图谱推荐备件
        for facts in graph.get("facts") or []:
            for spare in facts.get("spares", []):
                if spare.get("part_no"):
                    parts.append({"part_no": spare["part_no"], "quantity": 1,
                                  "stock_status": "PENDING_CHECK"})
        # 3) 证据切片中明确出现的备件编码
        generic = re.compile(r"\b[A-Z0-9]{2,}(?:-[A-Z0-9]{2,}){1,3}\b")
        for hit in hits[:3]:
            text = (hit.get("text") or "").upper()
            for part in pattern.findall(text):
                parts.append({"part_no": part, "quantity": 1, "stock_status": "PENDING_CHECK"})
            for part in generic.findall(text):
                if any(ch.isdigit() for ch in part) and not part.startswith("ERR"):
                    parts.append({"part_no": part, "quantity": 1, "stock_status": "PENDING_CHECK"})
            for phrase in re.findall(
                    r"[\u4e00-\u9fa5A-Za-z0-9\-]{2,18}(?:风扇|轴承|接触器|断路器|熔断器|继电器|模块)",
                    text):
                parts.append({"part_no": phrase, "quantity": 1, "stock_status": "PENDING_CHECK"})
        seen, unique = set(), []
        for part in parts:
            if part["part_no"] not in seen:
                seen.add(part["part_no"])
                unique.append(part)
        return unique[:10]

    def _evidence(self, ctx: Dict, graph: Dict, scada: Dict, hits: List[Dict]) -> List[Dict]:
        evidence: List[Dict] = []
        for hit in hits[:3]:
            source = str(hit.get("source") or "")
            etype = "HISTORICAL_CASE" if ("案例" in source or "故障库" in source) else "KNOWLEDGE_BASE"
            evidence.append({"source": source, "section": str(hit.get("section") or ""),
                             "evidence_type": etype, "source_type": "KNOWLEDGE",
                             "excerpt": truncate(hit.get("text") or "", 160)})
        for facts in graph.get("facts") or []:
            for path in facts.get("paths", [])[:2]:
                evidence.append({"source": "Neo4j故障图谱",
                                 "section": " → ".join(str(p) for p in path)[:160],
                                 "evidence_type": "KNOWLEDGE_GRAPH",
                                 "source_type": "KNOWLEDGE"})
        for point in (scada.get("points") or [])[:5]:
            if point.get("value") is None:
                continue
            evidence.append({"source": "Scada-LTS", "metric": point.get("xid"),
                             "value": point.get("value"), "unit": point.get("unit", ""),
                             "quality": point.get("quality", ""),
                             "data_status": point.get("data_status", "UNAVAILABLE"),
                             "evidence_type": "SCADA", "source_type": "KNOWLEDGE",
                             "excerpt": point.get("name", "")})
        for mem in (ctx.get("memory") or [])[:2]:
            evidence.append({"source": f"MEMORY:{mem.get('memory_id', '')}",
                             "section": mem.get("summary", "")[:120],
                             "evidence_type": "MEMORY", "source_type": "MEMORY"})
        evidence.append({"source": "电气安全红线十条", "section": "LOTO 五步与高压作业要求",
                         "evidence_type": "SAFETY_RULE", "source_type": "KNOWLEDGE"})
        return evidence[:12]

    @staticmethod
    def _urgency(ctx: Dict, safety: Dict) -> str:
        query = ctx.get("query") or ""
        if any(k in query for k in ("冒烟", "起火", "触电", "着火")):
            return "P0"
        if safety.get("high_risk"):
            return "P1"
        return "P2"
