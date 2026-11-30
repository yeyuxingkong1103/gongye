"""工单6（03-3）—— 三层记忆机制。

① 短期记忆：当前会话上下文（CacheStore，TTL）；
② 情景记忆：同一设备本次故障的排查历史（DocumentStore，按 device_id+session_id）；
③ 长期记忆：跨会话设备画像/历史案例（VectorStore + 元数据）。
记忆检索与知识证据用 source_type=MEMORY 区分，避免把历史记忆当当前证据。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.models import Chunk                              # noqa: E402
from farmind.storage import CacheStore, DocumentStore         # noqa: E402
from farmind.store import VectorStore                         # noqa: E402
from farmind.embedding import EmbeddingModel                  # noqa: E402


class MemoryManager:
    """三层记忆读写管理。"""

    def __init__(self) -> None:
        self.short_term = CacheStore()              # 层1：短期
        self.episodic = DocumentStore("episodic")   # 层2：情景
        self.long_term = VectorStore(EmbeddingModel())  # 层3：长期（向量库）
        self._mem_seq = 0

    # ---- 短期记忆 ----
    def save_short(self, session_id: str, context: Dict, ttl: float = 1800) -> None:
        """保存当前会话上下文（默认 TTL 30 分钟）。"""
        self.short_term.set(f"short:{session_id}", context, ttl=ttl)

    def get_short(self, session_id: str) -> Optional[Dict]:
        return self.short_term.get(f"short:{session_id}")

    # ---- 情景记忆 ----
    def save_episodic(self, device_id: str, session_id: str, record: Dict) -> None:
        """记录同一设备本次故障的排查过程。"""
        self.episodic.insert({"device_id": device_id, "session_id": session_id, **record})
        self.episodic.ensure_index("device_id")
        self.episodic.flush()

    def get_episodic(self, device_id: str) -> List[Dict]:
        return self.episodic.find_by("device_id", device_id)

    # ---- 长期记忆 ----
    def save_long_term(self, device_id: str, summary: str, metadata: Optional[Dict] = None) -> None:
        """把历史诊断沉淀为长期记忆（向量库，entity_id=device_id）。"""
        self._mem_seq += 1
        chunk = Chunk(
            chunk_id=f"MEM-{device_id}-{self._mem_seq}",
            doc_id="MEMORY", source="memory", section="历史诊断",
            content=summary, entity_id=device_id, memory_type="long_term",
            metadata={"source_type": "MEMORY", **(metadata or {})},
        )
        self.long_term.upsert([chunk])

    def retrieve_long_term(self, device_id: str, query: str, k: int = 3) -> List[Dict]:
        """新会话中检索该设备历史故障（按 entity_id 过滤）。"""
        hits = self.long_term.search(query, top_k=k, filters={"entity_id": device_id})
        return [{"chunk_id": c.chunk_id, "content": c.content, "entity_id": c.entity_id,
                 "source_type": "MEMORY", "score": round(s, 4)} for c, s in hits]

    def stats(self) -> Dict:
        return {"short_term_size": self.short_term.stats()["size"],
                "episodic_count": len(self.episodic.all()),
                "long_term_count": len(self.long_term)}


if __name__ == "__main__":
    m = MemoryManager()
    m.save_short("S1", {"q": "ERR04"})
    m.save_episodic("EQ-PORT-CRANE-03", "S1", {"query": "ERR04", "confidence": 0.9})
    m.save_long_term("EQ-PORT-CRANE-03", "曾因 IGBT 过热报 ERR04，更换 SP-INV-IGBT-03 修复")
    print(m.get_short("S1"))
    print(m.get_episodic("EQ-PORT-CRANE-03"))
    print("长期记忆检索:", m.retrieve_long_term("EQ-PORT-CRANE-03", "变频器过热"))
    print(m.stats())
