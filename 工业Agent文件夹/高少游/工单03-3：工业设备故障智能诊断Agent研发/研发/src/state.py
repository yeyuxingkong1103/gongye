# -*- coding: utf-8 -*-
"""Agent 状态定义。"""
from typing import Any, Dict, List, TypedDict


class AgentState(TypedDict, total=False):
    session_id: str
    asset_id: str
    symptom: str
    normalized: Dict[str, Any]
    evidence: List[Dict[str, Any]]
    candidates: List[Dict[str, Any]]
    confidence: float
    need_human: bool
    safety: Dict[str, Any]
    action: str
    step: int
    trace: List[Dict[str, Any]]
    answer: Dict[str, Any]


def new_state(session_id, asset_id, symptom):
    return AgentState(session_id=session_id, asset_id=asset_id, symptom=symptom, evidence=[],
                      candidates=[], confidence=0.0, need_human=False, safety={}, action="",
                      step=0, trace=[], answer={})
