"""诊断 Agent 的运行状态：一次请求在各节点间传递的上下文。"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class AgentState:
    """一次诊断请求的可变状态。"""
    question: str
    username: str = "anonymous"
    base: str = "华东基地"
    device_no: str = ""
    fault_code: str = ""
    scada_mode: str = ""
    create_workorder: bool = False

    normalized_query: str = ""
    slang_hits: List[List[str]] = field(default_factory=list)
    route: str = "edge"
    model: str = ""
    route_reason: str = ""
    evidence: List[Dict] = field(default_factory=list)
    graph_causes: List[Dict] = field(default_factory=list)
    graph_path: List[Dict] = field(default_factory=list)
    scada: Dict = field(default_factory=dict)
    spares: List[Dict] = field(default_factory=list)
    erp: Dict = field(default_factory=dict)
    structured: Dict = field(default_factory=dict)
    narrative: str = ""
    safety: Dict = field(default_factory=dict)
    workorder: Dict = field(default_factory=dict)
    cached: bool = False
    trace_id: str = ""
    cost: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    timings: Dict[str, float] = field(default_factory=dict)
    degraded: List[str] = field(default_factory=list)

    def fail_reasons(self) -> List[str]:
        """汇总降级原因，写入响应与 Trace。"""
        out = list(self.degraded)
        if self.scada.get("degraded"):
            out.append(self.scada.get("detail", "SCADA 降级"))
        return out
