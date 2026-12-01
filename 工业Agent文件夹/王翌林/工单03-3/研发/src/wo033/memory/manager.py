# -*- coding: utf-8 -*-
"""三层记忆管理器：短期(State+TTL) / 情景(设备+会话) / 长期(向量库+SQL 元数据)。

治理规则：
- 短期：TTL 默认 1800s，超时自动清理；
- 情景：按 device_id + session_id 归集，超过保留期归档到 ``episodic_archive``；
- 长期：仅写入已通过人工审核（或显式授权）的诊断结论；内容哈希去重；
- 检索结果统一带 ``source_type=MEMORY``，与 KNOWLEDGE 证据严格分列。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.stores import DocumentStore, SQLMetadataStore, TTLStore
from ..common.utils import now_iso, sha1_text, stable_hash, truncate
from .vector_store import MemoryVectorStore


class MemoryManager:
    """三层记忆管理器：短期(State+TTL) / 情景(设备+会话) / 长期(向量库+SQL 元数据)；集中维护该职责的数据与行为。"""
    def __init__(self, short: Optional[TTLStore] = None,
                 episodic: Optional[DocumentStore] = None,
                 sql: Optional[SQLMetadataStore] = None,
                 vectors: Optional[MemoryVectorStore] = None) -> None:
        self.short = short or TTLStore(CONFIG.REDIS_URL, "wo033:short")
        self.episodic = episodic or DocumentStore(CONFIG.MONGO_URI, CONFIG.MONGO_DB)
        self.sql = sql or SQLMetadataStore()
        self.vectors = vectors or MemoryVectorStore()

    # ---------------- 短期 ----------------
    def begin_session(self, session_id: str, device_id: str, query: str,
                      ttl_s: Optional[int] = None) -> Dict:
        key = f"session:{session_id}"
        existing = self.short.get(key) or {"messages": [], "device_id": device_id,
                                           "created_at": now_iso()}
        existing["last_query"] = query
        existing["updated_at"] = now_iso()
        self.short.set(key, existing, ttl_s or CONFIG.SESSION_TTL_S)
        return existing

    def add_turn(self, session_id: str, role: str, content: str, meta: Optional[Dict] = None,
                 ttl_s: Optional[int] = None) -> Dict:
        message = {"role": role, "content": truncate(content, 600), "at": now_iso(),
                   **(meta or {})}
        return self.short.append_message(f"session:{session_id}", message,
                                         ttl_s or CONFIG.SESSION_TTL_S)

    def get_short_context(self, session_id: str) -> Dict:
        return {"source_type": "MEMORY", "memory_tier": "short_term",
                "ttl_s": self.short.ttl(f"session:{session_id}"),
                "data": self.short.get(f"session:{session_id}") or {"messages": []}}

    # ---------------- 情景 ----------------
    def record_episode(self, state: Dict, output: Dict, approved: bool = False) -> Dict:
        device_id = state.get("device_id", "")
        session_id = state.get("session_id", "")
        diagnosis = (output or {}).get("fault_classification", {})
        summary = {
            "fault_code": diagnosis.get("fault_code", ""),
            "fault_type": diagnosis.get("fault_type", ""),
            "confidence": (output or {}).get("confidence_score"),
            "root_causes": [c.get("candidate") for c in diagnosis.get("root_cause", [])][:3],
            "review_status": (state.get("review") or {}).get("status", "NOT_REQUIRED"),
            "approved": approved,
        }
        content = f"{state.get('query', '')} => {summary}"
        doc = {
            "memory_id": f"EPI-{sha1_text(session_id + content)[:12]}",
            "device_id": device_id, "session_id": session_id,
            "summary": summary, "query": state.get("query", ""),
            "content_hash": stable_hash({"device": device_id, "session": session_id, "c": content}),
            "created_at": now_iso(),
            "expire_at": (datetime.now(timezone.utc) + timedelta(
                days=CONFIG.EPISODIC_RETENTION_DAYS)).isoformat(timespec="seconds"),
            "source": "diagnosis_agent",
        }
        result = self.episodic.upsert_by_hash("episodic", doc)
        if result.get("dedup"):
            return {"stored": False, "dedup": True, "memory_id": doc["memory_id"],
                    "backend": self.episodic.backend}
        return {"stored": True, "dedup": False, "memory_id": doc["memory_id"],
                "backend": self.episodic.backend}

    def get_episodic_context(self, device_id: str, session_id: str, limit: int = 5) -> List[Dict]:
        rows = self.episodic.find("episodic", {"device_id": device_id, "session_id": session_id},
                                  limit=limit)
        return [{**row, "source_type": "MEMORY", "memory_tier": "episodic"} for row in rows]

    # ---------------- 长期 ----------------
    def write_long_term(self, state: Dict, output: Dict, approved: bool) -> Dict:
        """未审核不入库；写入设备案例、故障码案例与设备画像三类记忆。"""
        if not approved:
            return {"written": 0, "skipped": "未通过人工审核/授权，禁止写入长期记忆"}
        diagnosis = output.get("fault_classification", {})
        device_id = diagnosis.get("device_id") or state.get("device_id", "")
        code = diagnosis.get("fault_code") or "UNKNOWN"
        causes = [c.get("candidate", "") for c in diagnosis.get("root_cause", [])][:4]
        base_text = (f"设备{device_id} 故障{code} {diagnosis.get('fault_type', '')}；"
                     f"候选根因：{'；'.join(causes)}；置信度{output.get('confidence_score')}")
        items = [
            {"text": base_text, "entity_id": device_id, "memory_type": "device_case",
             "device_id": device_id, "summary": diagnosis.get("fault_type", ""),
             "source": f"session:{state.get('session_id')}"},
            {"text": f"故障码{code} 历史诊断：{base_text}", "entity_id": code,
             "memory_type": "fault_case", "device_id": device_id,
             "summary": f"{code} 案例", "source": f"session:{state.get('session_id')}"},
            {"text": f"设备画像 {device_id}：最近故障 {code}，高置信候选 {causes[:2]}",
             "entity_id": device_id, "memory_type": "device_profile", "device_id": device_id,
             "summary": "设备画像", "source": "long_term_memory"},
        ]
        for item in items:
            self.sql.upsert({
                "memory_id": f"MEM-{stable_hash(item)[:12]}", "entity_id": item["entity_id"],
                "device_id": device_id, "memory_type": item["memory_type"],
                "source_type": "MEMORY", "content": item["text"],
                "content_hash": stable_hash(item["text"]), "source": item["source"],
                "created_at": now_iso(),
                "expire_at": (datetime.now(timezone.utc) + timedelta(days=365)).isoformat(timespec="seconds"),
                "archived": 0,
            })
        vector_result = self.vectors.add(items)
        return {"written": vector_result["added"], "dedup": vector_result["dedup"],
                "backend": vector_result["backend"], "sql": self.sql.backend}

    def retrieve(self, session_id: str, device_id: str, query: str,
                 fault_code: str = "", top_k: int = 3) -> Dict:
        short = self.get_short_context(session_id)
        episodic = self.get_episodic_context(device_id, session_id)
        long_device = self.vectors.search(query or device_id, entity_id=device_id,
                                          memory_type="device_case", top_k=top_k)
        long_fault = self.vectors.search(query or fault_code, entity_id=fault_code,
                                         memory_type="fault_case", top_k=top_k) if fault_code else []
        long_profile = self.vectors.search(device_id, entity_id=device_id,
                                           memory_type="device_profile", top_k=1)
        flat = []
        for row in long_device + long_fault + long_profile:
            flat.append({"memory_id": row.get("memory_id"), "entity_id": row.get("entity_id"),
                         "memory_type": row.get("memory_type"), "summary": row.get("summary", ""),
                         "score": row.get("score", 0.0), "created_at": row.get("created_at"),
                         "source_type": "MEMORY", "memory_tier": "long_term"})
        return {"short_term": short, "episodic": episodic, "long_term": flat,
                "memory_hits": flat, "stats": self.stats()}

    # ---------------- 治理 ----------------
    def cleanup(self) -> Dict:
        expired_short = self.short.cleanup()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=CONFIG.EPISODIC_RETENTION_DAYS)).isoformat(timespec="seconds")
        archived = self.episodic.archive("episodic", cutoff, "episodic_archive")
        sql_archived = self.sql.archive_expired(now_iso())
        return {"short_expired": expired_short, "episodic_archived": archived,
                "sql_archived": sql_archived, "at": now_iso()}

    def stats(self) -> Dict:
        return {"short": self.short.stats(), "episodic": {**self.episodic.stats(),
                                                          "documents": self.episodic.count("episodic")},
                "long_term": {**self.vectors.stats(), "sql": self.sql.stats()},
                "policy": {"short_ttl_s": CONFIG.SESSION_TTL_S,
                           "episodic_retention_days": CONFIG.EPISODIC_RETENTION_DAYS,
                           "source_type_split": "MEMORY vs KNOWLEDGE",
                           "write_requires_review": True}}

    def persistence_evidence(self) -> Dict:
        return {
            "short_term_redis": {"backend": self.short.backend, "keys": self.short.keys()[:10],
                                 "stats": self.short.stats()},
            "episodic_mongo": {"backend": self.episodic.backend,
                               "sample": self.episodic.find("episodic", {}, limit=3),
                               "count": self.episodic.count("episodic")},
            "long_term_vector": {"meta": self.vectors.stats(),
                                 "sample": self.vectors.records[:3]},
            "long_term_sql": {"stats": self.sql.stats(),
                              "rows": self.sql.query(limit=5)},
            "generated_at": now_iso(),
        }
