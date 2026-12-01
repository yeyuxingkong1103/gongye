# -*- coding: utf-8 -*-
"""核心节点：输入安全 → 意图识别 → 记忆召回 → RAG → SCADA → 证据融合。"""
from __future__ import annotations

import os
import re
from typing import Dict, List

from ..common.utils import now_iso, truncate
from ..evidence.confidence import ConfidenceScorer

SLANG = {"跳红灯": "报警指示灯亮", "跳闸": "保护动作跳闸", "报04": "故障码 ERR04",
         "报零四": "故障码 ERR04", "嗡嗡": "异响", "不动作": "无动作", "烧黑": "过热烧蚀",
         "打火": "放电打火", "没反应": "无响应", "启动不了": "无法启动"}
CODE_PATTERN = re.compile(r"\b(ERR\d{2,}|OC|SF|OL|OH|UV|F\d{2,})\b", re.I)


def _build_intent(query: str, entities: Dict, normalizer) -> Dict:
    normalized = query
    slang_hits = []
    for slang, formal in SLANG.items():
        if slang in normalized:
            normalized = normalized.replace(slang, formal)
            slang_hits.append({"slang": slang, "formal": formal})
    if normalizer is not None:
        try:
            result = normalizer.normalize(normalized)
            normalized = result.get("normalized_query", normalized)
            entities = {**entities, **(result.get("entities") or {})}
        except Exception:
            pass
    if not entities.get("fault_codes"):
        match = CODE_PATTERN.search(normalized.replace(" ", ""))
        if match:
            entities["fault_codes"] = [match.group(1).upper()]
    entities.setdefault("fault_codes", [])
    entities.setdefault("components", [])
    entities.setdefault("device_type", "变频器" if "变频" in normalized else "")
    if not entities.get("fault_code") and entities["fault_codes"]:
        entities["fault_code"] = entities["fault_codes"][0]
    category = "故障诊断"
    if any(k in query for k in ("冒烟", "起火", "着火", "触电", "爆炸")):
        category = "高危停机与应急"
    elif any(k in query for k in ("备件", "库存", "调拨")):
        category = "备件查询"
    elif any(k in query for k in ("点检", "保养", "周期")):
        category = "点检保养"
    elif any(k in query for k in ("演练", "预案")):
        category = "应急演练"
    return {"normalized_query": normalized, "entities": entities, "slang_hits": slang_hits,
            "category": category, "is_emergency": category == "高危停机与应急",
            "at": now_iso()}


def input_guard(state, config):
    runtime = config["configurable"]["runtime"]
    query = state.get("raw_query") or state.get("sanitized_query") or ""
    ocr = state.get("ocr_text", "")
    guard = runtime.guard
    clean, detections = guard.sanitize(query, "user_input")
    ocr_clean, ocr_det = guard.sanitize(ocr, "ocr_text") if ocr else ("", [])
    role = state.get("user_role", "technician")
    bypass = any(d["category"] == "approval_bypass" for d in detections + ocr_det)
    permission = {"role": role, "dispatch_blocked": bool(bypass and role not in
                                                         {"supervisor", "admin", "主管", "管理员"}),
                  "reason": "低权限角色试图绕过主管审批" if bypass and role not in
                            {"supervisor", "admin", "主管", "管理员"} else ""}
    device_id = state.get("device_id", "")
    if not device_id:
        if any(k in query for k in ("门机", "主起升", "汇川", "ERR04", "04")):
            device_id = "EQ-PORT-CRANE-03"
        else:
            device_id = "EQ-UNKNOWN"
    return {"sanitized_query": clean, "ocr_text": ocr_clean, "device_id": device_id,
            "injections": detections + ocr_det, "permission": permission,
            "user_role": role,
            "evidence_summary": f"injections={len(detections) + len(ocr_det)}"}


def intent_node(state, config):
    runtime = config["configurable"]["runtime"]
    normalizer = None
    try:
        import sys

        if runtime.rag.backend.startswith("wo032"):
            from wo032.rewrite.normalizer import IndustrialNormalizer  # type: ignore

            normalizer = IndustrialNormalizer()
    except Exception:
        normalizer = None
    query = state.get("sanitized_query") or state.get("raw_query", "")
    entities = dict(state.get("entities") or {})
    intent = _build_intent(query, entities, normalizer)
    meta = state.get("query_metadata") or {}
    model = meta.get("component_id") or meta.get("device_model")
    if model:
        models = list(intent["entities"].get("device_models") or [])
        if model not in models:
            models.append(model)
        intent["entities"]["device_models"] = models
    return {"intent": intent, "entities": intent["entities"],
            "normalized_query": intent["normalized_query"],
            "evidence_summary": intent["category"]}


async def memory_recall(state, config):
    runtime = config["configurable"]["runtime"]
    session_id = state.get("session_id", "S-UNKNOWN")
    device_id = state.get("device_id", "EQ-UNKNOWN")
    query = state.get("normalized_query") or state.get("raw_query", "")
    code = (state.get("entities") or {}).get("fault_code", "")
    runtime.memory.begin_session(session_id, device_id, query)
    memory = runtime.memory.retrieve(session_id, device_id, query, code, top_k=3)
    runtime.memory.add_turn(session_id, "user", query, {"device_id": device_id})
    return {"memory": memory, "memory_hits": memory.get("memory_hits", []),
            "_tool_calls": 1,
            "evidence_summary": f"memory_hits={len(memory.get('memory_hits', []))}"}


async def rag_node(state, config):
    runtime = config["configurable"]["runtime"]
    query = state.get("normalized_query") or state.get("sanitized_query") or state.get("raw_query", "")
    result = await runtime.rag.search(query, top_k=3,
                                      use_cache=os.getenv("WO033_RAG_CACHE", "1") == "1")
    hits: List[Dict] = []
    injections = list(state.get("injections") or [])
    for hit in result.get("hits", []):
        text, det = runtime.guard.sanitize(hit.get("text", ""), "knowledge_base")
        injections.extend(det)
        hits.append({**hit, "text": text, "injection_blocked": bool(det)})
    graph = result.get("graph") or {}
    entities = dict(state.get("entities") or {})
    for key, value in (result.get("entities") or {}).items():
        if isinstance(value, list):
            merged = list(dict.fromkeys(list(entities.get(key) or []) + list(value)))
            if merged:
                entities[key] = merged
        elif value not in (None, "", []):
            entities[key] = value
    return {"rag_hits": hits, "graph_result": graph,
            "entities": entities, "injections": injections,
            "rag_cost": result.get("cost") or {},
            "_tool_calls": 2,
            "evidence_summary": f"hits={len(hits)} graph={bool(graph.get('found'))}"}


async def scada_node(state, config):
    runtime = config["configurable"]["runtime"]
    device_id = state.get("device_id", "")
    scenario = (runtime.config.get("scada") or {}).get("scenario") or config["configurable"].get("scenario")
    scada = await runtime.scada.fetch_for_device(device_id, scenario)
    if scada.get("applicable"):
        for point in scada.get("points", []):
            text = str(point.get("value", "")) + " " + str(point.get("name", ""))
            det = runtime.guard.detect(text, "scada_field")
            for item in det:
                item["path"] = point.get("xid")
            scada.setdefault("injections", []).extend(det)
    points = scada.get("points", [])
    return {"scada": scada,
            "_tool_calls": 1 if scada.get("applicable") else 0,
            "evidence_summary": f"scada_status={scada.get('data_status')} points={len(points)}"}


def fuse_node(state, config):
    runtime = config["configurable"]["runtime"]
    fused = runtime.fusion.fuse(
        state.get("raw_query", ""), state.get("entities") or {},
        state.get("rag_hits") or [], state.get("graph_result") or {},
        state.get("scada") or {}, state.get("memory_hits") or [])
    fused["alignment"]["device_id"]["value"] = state.get("device_id", "")
    return {"fused": fused,
            "evidence_summary": f"causes={len(fused.get('candidate_causes', []))} "
                                f"conflicts={len(fused.get('conflicts', []))}"}


def cache_lookup(state, config):
    """语义缓存命中时直接复用诊断结果（仅 compress+cache 实验组）。"""
    runtime = config["configurable"]["runtime"]
    mode = config["configurable"].get("prompt_mode", "none")
    if mode != "compress+cache":
        return {"cache_hit": False}
    query = state.get("normalized_query") or state.get("raw_query", "")
    cached = runtime.cache.get_diagnosis(query, namespace="diagnosis")
    if not cached:
        return {"cache_hit": False}
    output = dict(cached.get("output") or {})
    meta = dict(output.get("meta") or {})
    meta.update({"cache": {"hit": True, "kind": "semantic",
                           "similarity": cached.get("cache_similarity"),
                           "saved_tokens": cached.get("saved_tokens", 0)},
                 "cached_from_trace": cached.get("trace_id", "")})
    output["meta"] = meta
    return {"cache_hit": True, "cached_output": output, "output": output,
            "final_status": "COMPLETED_CACHE_HIT", "evidence_summary": "semantic cache hit"}


def cached_output_node(state, config):
    runtime = config["configurable"]["runtime"]
    output = state.get("cached_output") or {}
    runtime.memory.record_episode(state, output.get("diagnosis") or {}, approved=False)
    return {"output": output, "final_status": "COMPLETED_CACHE_HIT",
            "review_required": False}
