# -*- coding: utf-8 -*-
"""结构化 Handoff：必须携带完整上下文，禁止裸转交；记录次数与内容哈希。"""
from __future__ import annotations

from typing import Dict, List

from ..common.utils import now_iso, stable_hash, truncate


class HandoffManager:
    """结构化 Handoff：必须携带完整上下文，禁止裸转交；记录次数与内容哈希；集中维护该职责的数据与行为。"""
    def __init__(self, max_handoffs: int = 8) -> None:
        self.max_handoffs = max_handoffs

    def build(self, from_agent: str, to_agent: str, reason: str, state: Dict,
              extra: Dict | None = None) -> Dict:
        diagnosis = state.get("diagnosis") or {}
        evidence_chain = diagnosis.get("evidence_sources") or []
        context = {
            "session_id": state.get("session_id"), "device_id": state.get("device_id"),
            "diagnosis": diagnosis, "evidence_chain": evidence_chain[:8],
            "confidence": state.get("confidence"), "safety": state.get("safety"),
            "fused_candidates": (state.get("fused") or {}).get("candidate_causes"),
            "query": state.get("raw_query"),
        }
        payload = {"from_agent": from_agent, "to_agent": to_agent, "reason": reason,
                   "context": context, **(extra or {})}
        payload["payload_hash"] = stable_hash(payload)
        payload["handoff_id"] = f"HO-{payload['payload_hash'][:10]}"
        payload["at"] = now_iso()
        payload["context_complete"] = all(k in context and context[k] not in (None, {}, [])
                                          for k in ("diagnosis", "evidence_chain", "session_id"))
        return payload

    def append(self, handoffs: List[Dict], handoff: Dict) -> Dict:
        handoffs = list(handoffs or [])
        if len(handoffs) >= self.max_handoffs:
            return {"handoffs": handoffs, "blocked": True,
                    "reason": f"超过最大 Handoff 次数 {self.max_handoffs}，转人工"}
        handoffs.append(handoff)
        return {"handoffs": handoffs, "blocked": False,
                "count": len(handoffs), "summary": truncate(
                    f"{handoff['from_agent']}→{handoff['to_agent']}: {handoff['reason']}", 120)}
