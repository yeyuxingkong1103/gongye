"""工单03-3 任务1/7：强类型 Agent State + Checkpoint + 三层记忆。

职责：定义 LangGraph 风格的强类型状态（含 session_id/设备/Query/证据/图谱/
      SCADA/结论/置信度/安全/节点/审核），实现中断恢复、步数与工具调用上限、
      短期/情景/长期三层记忆（source_type 区分 MEMORY vs KNOWLEDGE）。
说明：LangGraph StateGraph + MemorySaver/Redis 用可序列化 Python 状态代理，
      不冒充真实 LangGraph 运行结果；Checkpoint 落盘 JSON 可演示恢复。
"""
import copy
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from wo3_config import Wo3Config


class AgentState:
    """强类型诊断状态（字段与工单03-3任务1严格对应）。"""

    FIELDS = (
        "session_id", "device_id", "raw_query", "normalized_query",
        "retrieved_evidence", "graph_result", "scada_data", "conclusion",
        "confidence", "safety_check", "current_node", "human_review",
        "diagnosis_json", "handoff_count", "tool_calls", "steps",
        "source_types", "trace",
    )

    def __init__(self, session_id: str, device_id: str, raw_query: str) -> None:
        """初始化空状态，所有可选字段置空/零值。"""
        self.session_id = session_id
        self.device_id = device_id
        self.raw_query = raw_query
        self.normalized_query = ""
        self.retrieved_evidence: List[Dict] = []
        self.graph_result: List[Dict] = []
        self.scada_data: List[Dict] = []
        self.conclusion: Dict = {}
        self.confidence: float = 0.0
        self.safety_check: Dict = {}
        self.current_node = "input"
        self.human_review: Dict = {"required": False, "status": "PENDING"}
        self.diagnosis_json: Dict = {}
        self.handoff_count = 0
        self.tool_calls = 0
        self.steps = 0
        self.source_types: List[str] = []
        self.trace: List[Dict] = []

    def to_dict(self) -> Dict:
        """序列化状态（供 Checkpoint 与 Handoff 传递）。"""
        return {k: copy.deepcopy(getattr(self, k)) for k in self.FIELDS}

    @classmethod
    def from_dict(cls, data: Dict) -> "AgentState":
        """从字典恢复状态（Checkpoint 恢复入口）。"""
        state = cls(data.get("session_id", ""), data.get("device_id", ""),
                    data.get("raw_query", ""))
        for k in cls.FIELDS:
            if k in data:
                setattr(state, k, copy.deepcopy(data[k]))
        return state

    def step(self, node: str, detail: str = "") -> bool:
        """推进一步；超过最大步数强制终止并转人工。"""
        self.steps += 1
        self.current_node = node
        self.trace.append({"node": node, "detail": detail,
                           "ts": time.time(), "step": self.steps})
        if self.steps > Wo3Config.MAX_STEPS or \
                self.tool_calls > Wo3Config.MAX_TOOL_CALLS:
            self.human_review = {"required": True, "reason": "MAX_STEPS_EXCEEDED"}
            return False
        return True


class Checkpointer:
    """Checkpoint 持久化（MemorySaver → JSON 文件代理）。"""

    def __init__(self, path: Path = None) -> None:
        """初始化检查点存储路径。"""
        self.path = path or (Wo3Config.DATA / "wo3_checkpoints.json")
        self.snapshots: Dict[str, Dict] = {}
        if self.path.exists():
            self.snapshots = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, state: AgentState) -> None:
        """按 thread_id = session_id 保存检查点。"""
        self.snapshots[state.session_id] = state.to_dict()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.snapshots, ensure_ascii=False),
                             encoding="utf-8")

    def load(self, session_id: str) -> Optional[AgentState]:
        """从检查点恢复状态；不存在返回 None。"""
        data = self.snapshots.get(session_id)
        return AgentState.from_dict(data) if data else None

    def list_sessions(self) -> List[str]:
        """列出全部可恢复会话。"""
        return sorted(self.snapshots)


class MemorySystem:
    """三层记忆：短期(State)/情景(设备+会话)/长期(跨会话实体画像)。"""

    def __init__(self, store_dir: Path = None) -> None:
        """初始化记忆存储文件。"""
        self.dir = store_dir or Wo3Config.DATA
        self.dir.mkdir(parents=True, exist_ok=True)
        self.episodic = self._load("wo3_memory_episodic.json")
        self.long_term = self._load("wo3_memory_long_term.json")

    def _load(self, name: str) -> Dict:
        """读取记忆 JSON（不存在返回空字典）。"""
        p = self.dir / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _save(self, name: str, data: Dict) -> None:
        """写入记忆 JSON。"""
        (self.dir / name).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def save_episodic(self, device_id: str, session_id: str,
                      conclusion: Dict) -> None:
        """写入情景记忆（本次故障排查过程），带时间戳与来源。"""
        key = f"{device_id}::{session_id}"
        record = self.episodic.setdefault(key, [])
        record.append({"conclusion": conclusion, "ts": time.time(),
                       "source_type": "MEMORY", "memory_id": f"MEM-{len(record):04d}"})
        self._save("wo3_memory_episodic.json", self.episodic)

    def save_long_term(self, entity_id: str, profile: Dict) -> None:
        """写入长期记忆（跨会话设备画像），去重合并。"""
        current = self.long_term.get(entity_id, {})
        current.update(profile)
        current["source_type"] = "MEMORY"
        current["updated_at"] = time.time()
        self.long_term[entity_id] = current
        self._save("wo3_memory_long_term.json", self.long_term)

    def recall(self, entity_id: str, current_session: str) -> List[Dict]:
        """检索长期记忆并标注 source_type=MEMORY，避免冒充当前证据。"""
        out = []
        if entity_id in self.long_term:
            item = dict(self.long_term[entity_id])
            item["source_type"] = "MEMORY"
            out.append(item)
        for key, records in self.episodic.items():
            if key.startswith(entity_id + "::") and not key.endswith(current_session):
                for rec in records[-2:]:
                    out.append({**rec, "entity_id": entity_id})
        return out
