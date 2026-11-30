"""工单01 —— 接口契约与六要素 Schema。

把母胎产品要求的诊断六要素、ERP 库存、EAM 派工契约用 Pydantic 固化，
供后续 Agent、EAM、ERP 统一校验。字段与工单 PDF 的 JSON 契约一一对应。
"""

from __future__ import annotations

import sys
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pydantic import BaseModel, Field, field_validator   # noqa: E402


class Urgency(str, Enum):
    """故障紧急等级。"""
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class RootCause(BaseModel):
    """候选根因及状态（待检测确认 / 已确认）。"""
    candidate: str
    status: str = "待检测确认"


class FaultClassification(BaseModel):
    """要素1：故障分类与定位。"""
    device_id: str = Field(..., description="设备编号，如 EQ-PORT-CRANE-03")
    fault_type: str = Field(..., description="故障类型")
    fault_code: str = Field("", description="故障代码，如 ERR04")
    root_cause: List[RootCause] = Field(default_factory=list)


class EvidenceSource(BaseModel):
    """要素2：可溯源证据。"""
    source: str
    section: str = ""
    match_rate: Optional[float] = None
    evidence_type: str = "KNOWLEDGE"
    metric: Optional[str] = None
    value: Optional[Any] = None
    unit: Optional[str] = None
    quality: Optional[str] = None
    data_status: str = "MOCK"


class RepairStep(BaseModel):
    """要素4：带安全警告的维修步骤。"""
    step_order: int = Field(..., ge=1)
    action: str
    is_safety_warning: bool = False
    warning_source: str = ""


class SparePart(BaseModel):
    """要素5：备件清单。"""
    part_no: str
    part_name: str = ""
    quantity: int = Field(1, ge=1)
    bin_location: Optional[str] = None
    stock_status: str = "PENDING_CHECK"


class EstimatedHours(BaseModel):
    """要素6：预计工时与等级。"""
    estimated_hours: float = Field(..., gt=0)
    urgency_level: Urgency = Urgency.P2
    assignee_skill_required: str = ""


class DiagnosisPayload(BaseModel):
    """诊断六要素完整载荷（EAM 输入契约）。"""
    fault_classification: FaultClassification
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    evidence_sources: List[EvidenceSource] = Field(default_factory=list)
    repair_steps_with_safety: List[RepairStep] = Field(default_factory=list)
    required_spares: List[SparePart] = Field(default_factory=list)
    estimated_hours_and_level: EstimatedHours

    @field_validator("confidence_score")
    @classmethod
    def _round_conf(cls, v: float) -> float:
        """置信度保留 4 位小数。"""
        return round(float(v), 4)

    def missing_elements(self) -> List[str]:
        """返回空/缺失的要素名（空列表表示六要素齐全）。"""
        missing = []
        if not self.fault_classification.root_cause and not self.fault_classification.fault_type:
            missing.append("fault_classification")
        if self.confidence_score <= 0:
            missing.append("confidence_score")
        if not self.evidence_sources:
            missing.append("evidence_sources")
        if not self.repair_steps_with_safety:
            missing.append("repair_steps_with_safety")
        if not self.required_spares:
            missing.append("required_spares")
        if self.estimated_hours_and_level.estimated_hours <= 0:
            missing.append("estimated_hours_and_level")
        return missing

    def needs_human_review(self, threshold: float = 0.75) -> bool:
        """低置信度需转人工审核。"""
        return self.confidence_score < threshold


class CrossWarehouse(BaseModel):
    """跨仓调拨信息。"""
    site: str
    stock: int
    eta_days: float


class ERPInventoryResponse(BaseModel):
    """ERP 备件库存查询返回契约。"""
    part_no: str
    name: str
    local_stock: int
    safety_stock: int
    is_shortage: bool
    bin_location: Optional[str] = None
    cross_warehouse: List[CrossWarehouse] = Field(default_factory=list)
    stock_data_status: str = "MOCK"

    def shortage_alert(self) -> bool:
        """工程红线：本地无库存且标记缺件。"""
        return self.local_stock <= 0 and self.is_shortage


class EAMCreateAndDispatchRequest(BaseModel):
    """EAM 建单+派工请求（承接诊断六要素）。"""
    site_id: str
    diagnosis: DiagnosisPayload

    def to_eam_json(self) -> Dict[str, Any]:
        """展平为 EAM 期望的字段结构。"""
        d = self.diagnosis
        return {
            "site_id": self.site_id,
            "fault_classification": d.fault_classification.model_dump(),
            "confidence_score": d.confidence_score,
            "evidence_sources": [e.model_dump() for e in d.evidence_sources],
            "repair_steps_with_safety": [s.model_dump() for s in d.repair_steps_with_safety],
            "required_spares": [p.model_dump() for p in d.required_spares],
            "estimated_hours_and_level": d.estimated_hours_and_level.model_dump(),
        }


# 示例样例（用于单测与文档）
EXAMPLE_DIAGNOSIS = {
    "fault_classification": {
        "device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
        "fault_code": "ERR04",
        "root_cause": [{"candidate": "IGBT模块异常", "status": "待检测确认"}],
    },
    "confidence_score": 0.82,
    "evidence_sources": [
        {"source": "故障库/补充案例_起升变频器ERR04过流.md", "section": "案例 51",
         "match_rate": 0.94, "evidence_type": "HISTORICAL_CASE"},
        {"source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP", "value": 88,
         "unit": "℃", "quality": "GOOD", "data_status": "MOCK"},
    ],
    "repair_steps_with_safety": [
        {"step_order": 1, "is_safety_warning": True,
         "warning_source": "电气安全红线十条.md 第3条",
         "action": "【强制 LOTO】停电→验电→放电→挂接地线→挂牌上锁，母线电压<36V 方可开盖"},
        {"step_order": 2, "action": "使用摇表测量输出电缆相间及对地绝缘"},
    ],
    "required_spares": [
        {"part_no": "SP-INV-IGBT-03", "part_name": "IGBT模块 FF450R12KE4",
         "quantity": 1, "bin_location": "A-02-08", "stock_status": "INSTOCK"},
    ],
    "estimated_hours_and_level": {
        "estimated_hours": 2.5, "urgency_level": "P1",
        "assignee_skill_required": "高压电工持证",
    },
}


def load_example() -> DiagnosisPayload:
    """加载并校验示例诊断载荷。"""
    return DiagnosisPayload(**EXAMPLE_DIAGNOSIS)
