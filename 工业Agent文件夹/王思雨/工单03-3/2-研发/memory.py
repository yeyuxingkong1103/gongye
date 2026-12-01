"""诊断 Agent 三层记忆（工单03-3 记忆沉淀 / 工单05 情景记忆）。

- 工作记忆（working）：当前会话的中间状态与 trace，随会话结束归档。
- 语义记忆（semantic）：从诊断结论抽取的结构化事实（设备/故障码/根因/备件/处置），
  写入 docstore ``semantic_memory`` collection，供后续相似案例召回与知识沉淀。
- 情景记忆（episodic）：完整会话 trace（每节点输入输出、延迟、工具调用），
  写入 docstore ``traces`` collection，支撑 badcase 回溯与评测。
"""
from __future__ import annotations

import time
from typing import Any

from industrial_diag.storage import get_doc_store
from industrial_diag.utils.hashing import sha256_hex
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)


class AgentMemory:
    """三层记忆门面：工作记忆在内存，语义/情景记忆持久化到 docstore。"""

    def __init__(self) -> None:
        self._store = get_doc_store()
        self._working: dict[str, Any] = {}

    # ---- 工作记忆 ----
    def working_put(self, session_id: str, key: str, value: Any) -> None:
        self._working.setdefault(session_id, {})[key] = value

    def working_get(self, session_id: str, key: str, default: Any = None) -> Any:
        return self._working.get(session_id, {}).get(key, default)

    def working_snapshot(self, session_id: str) -> dict:
        return dict(self._working.get(session_id, {}))

    # ---- 语义记忆：抽取结构化事实 ----
    def sediment_semantic(self, session_id: str, query: str, diagnosis: dict | None,
                          retrieval: dict | None, scada: dict | None) -> str | None:
        if not diagnosis:
            return None
        diag = diagnosis.get("故障诊断", {}) if isinstance(diagnosis, dict) else {}
        fact = {
            "session_id": session_id,
            "fault_code": diag.get("故障代码"),
            "device": diag.get("故障设备"),
            "symptom": diag.get("故障现象"),
            "root_cause": (diagnosis.get("根因分析", {}) or {}).get("根因假设"),
            "confidence": diag.get("置信度"),
            "spares": [s.get("备件编号") for s in (diagnosis.get("备件清单") or []) if isinstance(s, dict)],
            "measures": (diagnosis.get("维修方案", {}) or {}).get("维修步骤"),
            "query": query,
            "evidence_sources": _evidence_sources(retrieval),
            "scada_signature": _scada_signature(scada),
            "_ts": time.time(),
        }
        doc_id = sha256_hex(fact)[:24]
        fact["_id"] = doc_id
        try:
            import asyncio
            asyncio.get_event_loop()
        except RuntimeError:
            loop_ok = True
        else:
            loop_ok = False
        if loop_ok:
            import asyncio as _a
            _a.run(self._store.insert_one("semantic_memory", fact))
        else:
            # 已在事件循环中：交由调用方或后台
            try:
                import asyncio as _a
                _a.ensure_future(self._store.insert_one("semantic_memory", fact))
            except Exception:  # noqa: BLE001
                pass
        logger.info("语义记忆沉淀: session=%s code=%s", session_id, fact["fault_code"])
        return doc_id

    # ---- 情景记忆：完整 trace ----
    def sediment_episodic(self, session_id: str, trace: list[dict], final: dict) -> str | None:
        doc = {
            "session_id": session_id,
            "trace": trace,
            "final_answer": final,
            "node_count": len(trace),
            "_ts": time.time(),
        }
        doc_id = sha256_hex(doc)[:24]
        doc["_id"] = doc_id
        try:
            import asyncio
            asyncio.get_event_loop()
        except RuntimeError:
            loop_ok = True
        else:
            loop_ok = False
        if loop_ok:
            import asyncio as _a
            _a.run(self._store.insert_one("traces", doc))
        logger.info("情景记忆沉淀: session=%s nodes=%d", session_id, len(trace))
        return doc_id

    def recall_episodic(self, fault_code: str | None = None, limit: int = 5) -> list[dict]:
        """召回相似历史情景（按故障码）。"""
        try:
            import asyncio as _a
            try:
                _a.get_event_loop()
                loop_running = True
            except RuntimeError:
                loop_running = False
            q = {"fault_code": fault_code} if fault_code else None
            if loop_running:
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    return ex.submit(_a.run, self._store.find("semantic_memory", q, limit)).result() or []
            return _a.run(self._store.find("semantic_memory", q, limit)) or []
        except Exception as e:  # noqa: BLE001
            logger.warning("情景记忆召回失败: %s", e)
            return []


def _evidence_sources(retrieval: dict | None) -> list[str]:
    if not retrieval:
        return []
    ev = retrieval.get("evidence") or []
    srcs = []
    for e in ev:
        if isinstance(e, dict) and e.get("source_file"):
            srcs.append(e["source_file"])
    return sorted(set(srcs))[:5]


def _scada_signature(scada: dict | None) -> dict:
    if not scada:
        return {}
    return {k: scada.get(k) for k in
            ("alarm_code", "dc_bus_voltage_v", "igbt_temp_c", "output_current_peak_a")
            if k in scada}


_memory: AgentMemory | None = None


def get_memory() -> AgentMemory:
    global _memory
    if _memory is None:
        _memory = AgentMemory()
    return _memory
