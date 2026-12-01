"""
工单03-3 LangGraph 节点（二）：多源证据融合、根因推理与置信度评估。

关键设计：
- 证据必须带来源、时间戳与数据状态（REAL/MOCK/FALLBACK/HISTORY）；
- 历史案例只能作为“参考”，不得直接认定为当前故障；
- 置信度由可核查的四类证据加权得到，不采用模型自报概率。
安全校验、人工审核与结构化输出见 nodes_output.py。
"""
from app import config
from app.models import EvidenceItem
from app.services.cache import count_tokens, get_governor
from app.services.confidence import get_evaluator
from app.services.llm import get_llm
from app.services.safety import get_safety_guard
from app.services.tracing import node_span
from app.tools.kg import get_kg


def _bump(state: dict, node: str, extra: dict) -> dict:
    """公共状态推进：记录当前节点并累加步数，供 nodes_output 复用。"""
    extra.update({"current_node": node, "step_count": state.get("step_count", 0) + 1})
    return extra


# ---------------- 1. 多源证据融合 ----------------
def fuse_node(state: dict) -> dict:
    """把知识、图谱、SCADA、标准、安全规则统一组织成证据链。"""
    with node_span(state["trace_id"], "evidence_fusion") as span:
        evidence = []
        conflicts = []
        guard = get_safety_guard()

        # E1 历史故障知识（明确标记 HISTORY，避免与当前现场混淆）
        for index, hit in enumerate(state.get("hits", []), start=1):
            injection = guard.detect_injection(hit["content"])
            if injection:
                conflicts.append(f"知识库文档 {hit['source']} 检测到疑似注入语句，已隔离")
            evidence.append(EvidenceItem(
                evidence_id=f"E1-{index:03d}", evidence_type="HISTORICAL_CASE",
                source=hit["source"], section=hit["section"],
                content=guard.sanitize_external(hit["content"])[:220],
                score=hit["score"], data_status="HISTORY",
            ).model_dump())

        # E2 知识图谱关系
        graph = state.get("graph_result", {})
        for index, relation in enumerate(graph.get("relations", [])[:10], start=1):
            evidence.append(EvidenceItem(
                evidence_id=f"E2-{index:03d}", evidence_type="GRAPH", source="Neo4j/工业知识图谱",
                section=graph.get("component", ""),
                content=f"{relation['head']} --{relation['relation']}--> {relation['tail']}",
                score=0.75, data_status="REAL",
            ).model_dump())

        # E3 现场实时数据（含告警、测点、质量位、时间戳）
        scada = state.get("scada", {})
        for index, alarm in enumerate(scada.get("alarms", []), start=1):
            evidence.append(EvidenceItem(
                evidence_id=f"E3-A{index:02d}", evidence_type="SCADA_ALARM", source="Scada-LTS",
                section="活跃告警", content=f"{alarm['code']} {alarm['message']}（{alarm['level']}）",
                score=0.95 if alarm["active"] else 0.5, data_status=alarm.get("data_status", "MOCK"),
                timestamp=alarm.get("timestamp"),
            ).model_dump())
        for index, point in enumerate(scada.get("points", []), start=1):
            evidence.append(EvidenceItem(
                evidence_id=f"E3-P{index:02d}", evidence_type="SCADA_POINT", source="Scada-LTS",
                section=point["name"],
                content=f"{point['name']}={point['value']}{point['unit']}，质量位 {point['quality']}，"
                        f"阈值 {point.get('warning_threshold')}",
                score=0.9 if point["quality"] == "GOOD" else 0.4,
                data_status=point.get("data_status", "MOCK"), timestamp=point.get("timestamp"),
            ).model_dump())

        # E4 点检标准阈值
        thresholds = [p for p in scada.get("points", []) if p.get("warning_threshold") is not None]
        if thresholds:
            evidence.append(EvidenceItem(
                evidence_id="E4-001", evidence_type="STANDARD", source="设备点检标准/设备档案",
                section="参数阈值", content="；".join(
                    f"{p['name']} 预警 {p['warning_threshold']}{p['unit']}" for p in thresholds),
                score=0.85, data_status="REAL",
            ).model_dump())

        # E5 安全规则
        if guard.rules:
            evidence.append(EvidenceItem(
                evidence_id="E5-001", evidence_type="SAFETY", source="电气安全红线十条.md",
                section="安全红线",
                content=f"共加载 {len(guard.rules)} 条红线；停电、验电、放电、接地、挂牌上锁为强制要求",
                score=1.0, data_status="REAL",
            ).model_dump())

        # 已确认事实：只写“当前确实发生”的可验证信息
        confirmed = []
        for alarm in scada.get("alarms", []):
            if alarm.get("active") and alarm.get("code") == state.get("fault_code"):
                confirmed.append(f"SCADA 显示 {alarm['code']} {alarm['message']} 处于活跃状态"
                                 f"（数据状态 {alarm.get('data_status', 'MOCK')}）")
        for point in scada.get("points", []):
            if point.get("exceeded"):
                confirmed.append(f"{point['name']} 实测 {point['value']}{point['unit']}，"
                                 f"达到/超过预警值 {point.get('warning_threshold')}{point['unit']}"
                                 f"（数据状态 {point.get('data_status', 'MOCK')}）")
        if not scada.get("alarms") and state.get("fault_code") != "UNKNOWN":
            conflicts.append("用户描述有故障码，但 SCADA 无对应活跃告警，存在证据冲突")

        # 待验证事项：每条候选根因的现场验证方法
        pending = [cause["verification"] for cause in graph.get("candidate_causes", [])
                   if cause.get("verification")]

        span["evidence_digest"] = f"evidence={len(evidence)}, conflicts={len(conflicts)}"
        return _bump(state, "evidence_fusion", {
            "evidence": evidence,
            "confirmed_facts": confirmed,
            "pending_verification": pending,
            "conflicts": conflicts,
        })


# ---------------- 2. 根因推理 ----------------
def reason_node(state: dict) -> dict:
    """基于证据给候选根因排序，并生成含安全步骤的维修方案草稿。"""
    with node_span(state["trace_id"], "root_cause_reasoning") as span:
        query = state.get("normalized_query", "") + " " + " ".join(state.get("symptoms", []))
        points = state.get("scada", {}).get("points", [])
        exceeded_text = " ".join(p["name"] for p in points if p.get("exceeded"))
        causes = []
        for cause in state.get("graph_result", {}).get("candidate_causes", []):
            score = 0.5
            for keyword in cause.get("keywords", []):
                if keyword.lower() in query.lower():
                    score += 0.12
                if keyword in exceeded_text:
                    score += 0.15
            for ref in cause.get("case_refs", []):
                if any(ref in hit["section"] for hit in state.get("hits", [])):
                    score += 0.08
            if state.get("scada", {}).get("data_status") in ("FALLBACK", "UNAVAILABLE"):
                score -= 0.1
            causes.append({**cause, "score": round(min(1.0, max(0.0, score)), 3)})
        causes.sort(key=lambda item: item["score"], reverse=True)

        # 维修步骤：LOTO 首步 + 证据化检测 + 更换 + 复测 + 记录
        steps = [{"step_order": 1, "is_safety_warning": True,
                  "action": "按照电气安全红线执行停电、验电、放电、挂接地线、挂牌上锁（LOTO），并断开上一级电源",
                  "safety_note": "由具备电气作业资质的人员执行；验电器须在有效期内并逐相验电"}]
        steps.append({"step_order": 2, "is_safety_warning": False,
                      "action": "读取变频器故障记录与 SCADA 历史曲线，记录故障码、发生时刻与频次",
                      "safety_note": ""})
        for cause in causes[:3]:
            steps.append({"step_order": len(steps) + 1, "is_safety_warning": False,
                          "action": f"检测确认「{cause['candidate']}」：{cause['verification']}",
                          "safety_note": ""})
        steps.append({"step_order": len(steps) + 1, "is_safety_warning": False,
                      "action": "更换经检测确认损坏的部件，备件型号与库存须由 ERP 核验后再领用",
                      "safety_note": ""})
        steps.append({"step_order": len(steps) + 1, "is_safety_warning": False,
                      "action": "清理工具、拆除接地线、按“谁挂牌谁摘牌”恢复送电，空载试运行并观察电流与温度",
                      "safety_note": ""})
        steps.append({"step_order": len(steps) + 1, "is_safety_warning": False,
                      "action": "填写维修记录并提交专家审核，审核通过后方可沉淀到知识库",
                      "safety_note": ""})

        confidence = state.get("confidence", {}).get("score", 0.0)
        summary = get_llm().compose_summary(
            state.get("device_name", ""), state.get("fault_code", ""), state.get("fault_name", ""),
            state.get("hits", []), causes, state.get("scada", {}), confidence,
        )
        tokens = count_tokens(summary)
        get_governor().tracker.record("root_cause_reasoning", config.LLM_MODEL,
                                      count_tokens(query), tokens,
                                      latency_ms=span.get("duration_ms", 0))
        span["tokens"] = tokens
        span["evidence_digest"] = f"causes={len(causes)}, steps={len(steps)}"
        return _bump(state, "root_cause_reasoning", {
            "candidate_causes": causes, "draft_steps": steps, "summary_text": summary,
        })


# ---------------- 3. 置信度 ----------------
def confidence_node(state: dict) -> dict:
    """置信度评估：四类证据加权 + 扣分项，输出可解释依据。"""
    with node_span(state["trace_id"], "confidence_assessment") as span:
        from app.models import GraphResult, RetrievalHit
        hits = [RetrievalHit(**hit) for hit in state.get("hits", [])]
        graph = GraphResult(**state.get("graph_result", {}))
        result = get_evaluator().evaluate(
            hits, graph, state.get("scada", {}), state.get("fault_code", "UNKNOWN"),
            state.get("symptoms", []), state.get("injection_hits", []),
        )
        # 置信度确定后重写诊断说明，避免出现“综合置信度 0.00”的口径错误
        summary = get_llm().compose_summary(
            state.get("device_name", ""), state.get("fault_code", ""), state.get("fault_name", ""),
            state.get("hits", []), state.get("candidate_causes", []), state.get("scada", {}),
            result["score"],
        )
        span["evidence_digest"] = f"score={result['score']}, decision={result['decision']}"
        return _bump(state, "confidence_assessment", {"confidence": result, "summary_text": summary})
