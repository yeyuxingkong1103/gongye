"""
工单03-3 数据模型定义。

作用：
1. 用 Pydantic 定义请求 / 响应 / 诊断 JSON 的强类型结构，保证“强制结构化输出”可校验；
2. 诊断输出严格对齐工单要求的六要素：故障分类、置信度、证据来源、维修步骤（含安全）、
   备件需求、工时与故障等级。
"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------- 1. 证据与工具返回 ----------
class EvidenceItem(BaseModel):
    """统一证据条目：所有证据必须可溯源，禁止无来源结论。"""
    evidence_id: str = Field(..., description="证据编号，如 E1-001")
    evidence_type: str = Field(..., description="证据类型：HISTORICAL_CASE/GRAPH/SCADA/STANDARD/SAFETY/MEMORY")
    source: str = Field(..., description="来源文件或系统名称")
    section: Optional[str] = Field(None, description="来源章节/案例编号")
    content: str = Field(..., description="证据摘要")
    score: float = Field(0.0, ge=0, le=1, description="相关性或可信度得分")
    data_status: str = Field("REAL", description="数据状态：REAL/MOCK/HISTORY/UNAVAILABLE")
    timestamp: Optional[str] = Field(None, description="数据时间戳")


class SCADAPoint(BaseModel):
    """SCADA 测点：必须包含数值、单位、时间戳与 Quality Flag。"""
    xid: str
    name: str
    value: Optional[float] = None
    unit: str = ""
    quality: str = Field("GOOD", description="GOOD/BAD/UNCERTAIN/STALE")
    timestamp: Optional[str] = None
    warning_threshold: Optional[float] = None
    trip_threshold: Optional[float] = None
    exceeded: bool = False
    data_status: str = Field("MOCK", description="REAL/MOCK/FALLBACK")


class SCADAAlarm(BaseModel):
    """活跃告警。"""
    alarm_id: str
    code: str
    message: str
    level: str = "WARN"
    active: bool = True
    timestamp: Optional[str] = None
    data_status: str = "MOCK"


class RetrievalHit(BaseModel):
    """工业增强 RAG 的检索命中。"""
    doc_id: str
    source: str
    section: str
    content: str
    score: float
    bm25_score: float = 0.0
    dense_score: float = 0.0
    rrf_score: float = 0.0


class GraphRelation(BaseModel):
    """知识图谱关系三元组。"""
    head: str
    relation: str
    tail: str


class GraphResult(BaseModel):
    """图谱查询结果：设备-部件-故障码-候选根因。"""
    device_id: str
    component: str = ""
    fault_code: str = ""
    fault_name: str = ""
    relations: List[GraphRelation] = Field(default_factory=list)
    candidate_causes: List[Dict[str, Any]] = Field(default_factory=list)


# ---------- 2. 诊断结论 ----------
class RootCause(BaseModel):
    """候选根因：必须标注状态，区分“已确认事实”与“待检测确认”。"""
    candidate: str
    status: str = Field("待检测确认", description="已确认/待检测确认/待现场核验/已排除")
    support_evidence: List[str] = Field(default_factory=list)
    verification: str = Field("", description="现场验证方法")


class RepairStep(BaseModel):
    """维修步骤：首步必须为 LOTO 安全隔离。"""
    step_order: int
    is_safety_warning: bool = False
    action: str
    safety_note: str = ""


class RequiredSpare(BaseModel):
    """备件需求；库存状态由 03-4 ERP 核验，03-3 不得假设有货。"""
    part_no: str
    name: str
    quantity: int = 1
    stock_status: str = Field("PENDING_CHECK", description="PENDING_CHECK/UNKNOWN")


class HoursAndLevel(BaseModel):
    """工时与故障等级。"""
    estimated_hours: float
    urgency_level: str = Field("P2", description="P1(紧急)/P2(重要)/P3(一般)")
    assignee_skill_required: str = ""


class FaultClassification(BaseModel):
    """故障分类。"""
    device_id: str
    device_name: str = ""
    site: str = ""
    fault_type: str
    fault_code: str
    root_cause: List[RootCause] = Field(default_factory=list)


class DiagnosisOutput(BaseModel):
    """最终强制 JSON 输出（六要素）。"""
    fault_classification: FaultClassification
    confidence_score: float = Field(..., ge=0, le=1)
    confidence_basis: Dict[str, Any] = Field(default_factory=dict)
    evidence_sources: List[EvidenceItem] = Field(default_factory=list)
    repair_steps_with_safety: List[RepairStep] = Field(default_factory=list)
    required_spares: List[RequiredSpare] = Field(default_factory=list)
    estimated_hours_and_level: HoursAndLevel
    # 以下为可追溯性附加字段（不替代六要素，用于人工审核与工单承接）
    diagnosis_summary: str = ""
    confirmed_facts: List[str] = Field(default_factory=list)
    pending_verification: List[str] = Field(default_factory=list)
    safety_check: Dict[str, Any] = Field(default_factory=dict)
    review: Dict[str, Any] = Field(default_factory=dict)
    data_authenticity: Dict[str, str] = Field(default_factory=dict)
    trace_id: str = ""
    session_id: str = ""
    agent_mode: str = "single"


# ---------- 3. 接口请求 ----------
class DiagnosisRequest(BaseModel):
    """诊断请求：query 为一线技师的自然语言描述。"""
    query: str = Field(..., min_length=2, description="故障描述，如“主起升变频器跳红灯报04”")
    device_id: Optional[str] = Field(None, description="设备编号，不传则由 Agent 从描述中抽取")
    session_id: Optional[str] = Field(None, description="会话ID，用于多轮与断点恢复")
    mode: str = Field("single", description="single=单体Agent；multi=Supervisor多Agent")
    scada_mode: str = Field("normal", description="normal=正常；fault=注入SCADA故障；off=关闭SCADA")
    auto_review: bool = Field(True, description="是否自动完成人工审核（演示用），false 时中断等待审核")


class ReviewRequest(BaseModel):
    """人工审核提交。"""
    decision: str = Field(..., description="approve/reject/supplement")
    reviewer: str = Field("张工", description="审核人")
    comment: str = Field("", description="审核意见")
