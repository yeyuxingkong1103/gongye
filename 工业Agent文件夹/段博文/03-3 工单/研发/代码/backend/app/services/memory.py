"""
工单03-3 分层记忆模块。

三层记忆：
1. 短期记忆：当前会话多轮上下文，存放于 Agent State + Redis（开发态内存字典，带 TTL）；
2. 情景记忆：同一设备本次故障的排查过程，按 device_id + session_id 存 MongoDB
   （开发态落盘为 JSON 文档，字段与 MongoDB 文档一致）；
3. 长期记忆：跨会话的设备画像与历史案例，存向量库 + MySQL 元数据
   （开发态使用 JSON 向量索引 + SQLite 元数据表，生产替换为 Milvus + MySQL）。

重要约束：记忆检索结果必须带 source_type=MEMORY，禁止与当前知识证据（KNOWLEDGE）混淆。
"""
import hashlib
import json
import math
import sqlite3
import time
from datetime import datetime
from typing import Dict, List

from app import config
from app.data_loader import tokenize


def _vector(text: str) -> Dict[str, float]:
    """把文本转为稀疏词频向量，用于本地相似度计算（生产用 Embedding 模型）。"""
    tokens = tokenize(text)
    freq: Dict[str, float] = {}
    for token in tokens:
        freq[token] = freq.get(token, 0.0) + 1.0
    norm = math.sqrt(sum(v * v for v in freq.values())) or 1.0
    return {k: v / norm for k, v in freq.items()}


def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
    return sum(v * b.get(k, 0.0) for k, v in a.items())


class ShortTermMemory:
    """短期记忆：Redis 优先，未配置时使用带 TTL 的内存字典。"""

    def __init__(self):
        self._memory: Dict[str, Dict] = {}
        self._redis = None
        if config.REDIS_URL:
            try:
                import redis  # 延迟导入，未安装/未配置时不影响离线运行
                self._redis = redis.from_url(config.REDIS_URL, decode_responses=True)
                self._redis.ping()
            except Exception:
                self._redis = None

    def put(self, session_id: str, payload: Dict) -> None:
        data = {"payload": payload, "ts": time.time()}
        if self._redis:
            self._redis.setex(f"agent:short:{session_id}", config.SESSION_TTL_SECONDS,
                              json.dumps(data, ensure_ascii=False))
            return
        self._memory[session_id] = data

    def get(self, session_id: str) -> Dict:
        if self._redis:
            raw = self._redis.get(f"agent:short:{session_id}")
            return json.loads(raw)["payload"] if raw else {}
        item = self._memory.get(session_id)
        if not item:
            return {}
        if time.time() - item["ts"] > config.SESSION_TTL_SECONDS:
            self._memory.pop(session_id, None)  # 超时清理
            return {}
        return item["payload"]

    def cleanup(self) -> int:
        """清理过期会话，返回清理数量（Session 超时策略）。"""
        now = time.time()
        expired = [k for k, v in self._memory.items() if now - v["ts"] > config.SESSION_TTL_SECONDS]
        for key in expired:
            self._memory.pop(key, None)
        return len(expired)


class EpisodicMemory:
    """情景记忆：按设备追加本次故障排查过程。"""

    def __init__(self):
        self.dir = config.MEMORY_DIR / "episodic"
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, device_id: str):
        return self.dir / f"{device_id}.json"

    def append(self, device_id: str, session_id: str, summary: str, detail: Dict) -> Dict:
        records = self.list(device_id)
        record = {
            "memory_id": f"EP-{device_id}-{int(time.time() * 1000)}",
            "device_id": device_id,
            "session_id": session_id,
            "summary": summary,
            "detail": detail,
            "timestamp": datetime.now().isoformat(),
            "source_type": "MEMORY",
        }
        records.append(record)
        self._path(device_id).write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        return record

    def list(self, device_id: str) -> List[Dict]:
        path = self._path(device_id)
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))


class LongTermMemory:
    """长期记忆：向量检索 + SQLite 元数据（生产为 Milvus + MySQL）。"""

    def __init__(self):
        self.dir = config.MEMORY_DIR / "long_term"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.dir / "vectors.json"
        self.db_file = self.dir / "meta.db"
        self._init_db()
        self.entries: List[Dict] = self._load()

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.db_file)
        conn.execute(
            """CREATE TABLE IF NOT EXISTS memory_meta (
                   memory_id TEXT PRIMARY KEY,
                   entity_id TEXT, memory_type TEXT, source TEXT,
                   created_at TEXT, verified INTEGER
               )"""
        )
        conn.commit()
        conn.close()

    def _load(self) -> List[Dict]:
        if not self.index_file.exists():
            return []
        data = json.loads(self.index_file.read_text(encoding="utf-8"))
        for item in data:
            item["_vec"] = _vector(item["text"])
        return data

    def _save(self) -> None:
        payload = [{k: v for k, v in item.items() if k != "_vec"} for item in self.entries]
        self.index_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def write(self, entity_id: str, memory_type: str, text: str, source: str, verified: bool = False) -> Dict:
        """写入长期记忆：先做重复检测，再写向量索引与元数据。"""
        vector = _vector(text)
        for item in self.entries:
            if item["entity_id"] == entity_id and _cosine(vector, item["_vec"]) > 0.88:
                return {"memory_id": item["memory_id"], "merged": True}  # 重复案例合并
        memory_id = "LM-" + hashlib.md5(f"{entity_id}{text}{time.time()}".encode()).hexdigest()[:12]
        record = {
            "memory_id": memory_id, "entity_id": entity_id, "memory_type": memory_type,
            "text": text, "source": source, "timestamp": datetime.now().isoformat(),
            "verified": verified, "source_type": "MEMORY", "_vec": vector,
        }
        self.entries.append(record)
        self._save()
        conn = sqlite3.connect(self.db_file)
        conn.execute("INSERT OR REPLACE INTO memory_meta VALUES (?,?,?,?,?,?)",
                     (memory_id, entity_id, memory_type, source, record["timestamp"], int(verified)))
        conn.commit()
        conn.close()
        return {"memory_id": memory_id, "merged": False}

    def search(self, entity_id: str, query: str, top_k: int = 3) -> List[Dict]:
        """按实体与语义相似度检索长期记忆；结果显式标注 source_type=MEMORY。"""
        qv = _vector(query)
        scored = []
        for item in self.entries:
            if item["entity_id"] != entity_id:
                continue
            scored.append((_cosine(qv, item["_vec"]), item))
        scored.sort(key=lambda kv: kv[0], reverse=True)
        return [{"score": round(score, 4), "memory_id": item["memory_id"],
                 "text": item["text"], "memory_type": item["memory_type"],
                 "timestamp": item["timestamp"], "source_type": "MEMORY"}
                for score, item in scored[:top_k] if score > 0.05]


class MemoryManager:
    """记忆管理器：统一对外暴露三层记忆能力。"""

    def __init__(self):
        self.short = ShortTermMemory()
        self.episodic = EpisodicMemory()
        self.long = LongTermMemory()

    def save_diagnosis(self, state: Dict) -> Dict:
        """诊断完成后写入短期 / 情景 / 长期记忆。"""
        session_id = state.get("session_id", "unknown")
        device_id = state.get("device_id", "unknown")
        diagnosis = state.get("diagnosis", {})
        summary = diagnosis.get("diagnosis_summary", "")
        confidence = diagnosis.get("confidence_score", 0)

        self.short.put(session_id, {
            "last_query": state.get("raw_query"), "device_id": device_id,
            "fault_code": state.get("fault_code"), "turns": state.get("turn", 1),
        })
        self.episodic.append(device_id, session_id, summary, {
            "fault_code": state.get("fault_code"), "confidence": confidence,
            "root_causes": [c["candidate"] for c in diagnosis.get("fault_classification", {}).get("root_cause", [])],
        })
        result = self.long.write(
            entity_id=device_id, memory_type="FAULT_CASE",
            text=f"设备{device_id} 故障{state.get('fault_code')}：{summary}",
            source=f"session:{session_id}", verified=confidence >= config.CONFIDENCE_HIGH_THRESHOLD,
        )
        return result


_manager = None


def get_memory() -> MemoryManager:
    """获取记忆管理器单例。"""
    global _manager
    if _manager is None:
        _manager = MemoryManager()
    return _manager
