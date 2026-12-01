# -*- coding: utf-8 -*-
"""三层记忆验收：TTL、设备+会话情景、长期向量/去重/来源分列/过期归档。"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Dict

from ..agent.runner import run_diagnosis
from ..agent.runtime import AgentRuntime
from ..common.config import CONFIG
from ..common.utils import json_write, now_iso
from ..memory.manager import MemoryManager


def _seed_case() -> Dict:
    return {
        "session_id": "MEM-SEED-001", "device_id": "EQ-PORT-CRANE-03",
        "query": "主起升变频器ERR04，检查发现IGBT模块过热",
        "diagnosis": {
            "fault_classification": {
                "device_id": "EQ-PORT-CRANE-03", "fault_type": "加速运行过电流",
                "fault_code": "ERR04",
                "root_cause": [{"candidate": "IGBT模块过热/驱动异常", "status": "已确认",
                                "support": ["现场测温88℃"], "confidence": 0.86}],
            },
            "confidence_score": 0.86, "evidence_sources": [],
            "repair_steps_with_safety": [], "required_spares": [],
            "estimated_hours_and_level": {"estimated_hours": 2, "urgency_level": "P1",
                                          "assignee_skill_required": "高压电工"},
        },
    }


async def run_memory_eval(runtime: AgentRuntime) -> Dict:
    memory = runtime.memory
    seed = _seed_case()
    first = memory.write_long_term(seed, seed["diagnosis"], approved=True)
    second = memory.write_long_term(seed, seed["diagnosis"], approved=True)
    query = "门机主起升IGBT过热导致ERR04，之前怎么处理的？"
    retrieved = memory.retrieve("MEM-NEW-SESSION-001", "EQ-PORT-CRANE-03", query, "ERR04", top_k=3)
    diag = await run_diagnosis(runtime, query, session_id="MEM-NEW-SESSION-001",
                               device_id="EQ-PORT-CRANE-03", mode="eval")
    full = diag.get("full_state") or {}
    diagnosis = (diag.get("output") or {}).get("diagnosis") or {}
    memory_evidence = [e for e in diagnosis.get("evidence_sources", [])
                       if e.get("evidence_type") == "MEMORY"]
    knowledge_evidence = [e for e in diagnosis.get("evidence_sources", [])
                          if e.get("evidence_type") != "MEMORY"]
    # TTL 过期
    memory.short.set("ttl:test", {"ok": True}, ttl_s=1)
    time.sleep(1.2)
    ttl_expired = memory.short.get("ttl:test") is None
    # 情景归档
    old = datetime.now(timezone.utc) - timedelta(days=CONFIG.EPISODIC_RETENTION_DAYS + 5)
    memory.episodic.insert_one("episodic", {
        "memory_id": "EPI-OLD-TEST", "device_id": "EQ-OLD", "session_id": "S-OLD",
        "created_at": old.isoformat(timespec="seconds"), "content_hash": "old-test",
        "summary": {"fault_code": "OLD"}})
    cleanup = memory.cleanup()
    report = {
        "generated_at": now_iso(),
        "write_first": first, "write_second_dedup": second,
        "retrieval": {"long_term_hits": retrieved.get("long_term", [])[:3],
                      "episodic": retrieved.get("episodic", []),
                      "short_ttl_s": retrieved.get("short_term", {}).get("ttl_s")},
        "diagnosis_memory_used": len(memory_evidence),
        "diagnosis_knowledge_used": len(knowledge_evidence),
        "source_type_split_ok": bool(memory_evidence) and bool(knowledge_evidence),
        "memory_evidence": memory_evidence[:2],
        "ttl_expired": ttl_expired,
        "cleanup": cleanup,
        "persistence": memory.persistence_evidence(),
    }
    json_write(CONFIG.EVAL_DIR / "memory_report.json", report)
    return report
