# -*- coding: utf-8 -*-
"""任务3：统一知识 Schema（14 业务字段）与置信度/复核规则。

统一字段（工单03-1 任务3）
------------------------
device_type / device_id / subsystem / component_id / component_name /
fault_code / fault_symptom / root_cause / repair_action /
safety_requirement / spare_part_no / source_document / source_section /
source_page

约束
----
* 缺失信息一律置 ``None`` 并标记 ``needs_review``，禁止编造；
* 每个字段带置信度，低于阈值（默认 0.75）即触发人工复核；
* 额外保留 device_model（MongoDB 索引要求）、排查步骤、预防措施、备件列表等
  增强字段，不替代 14 个标准字段。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

from ..common.config import CONFIG


@dataclass
class KnowledgeItem:
    """一条标准化工业知识。"""

    item_id: str
    doc_id: str
    doc_type: str                       # fault_case / topic / reference
    category: str
    system: str
    title: str
    content: str
    # ---- 14 个统一字段 ----
    device_type: Optional[str] = None
    device_id: Optional[str] = None
    subsystem: Optional[str] = None
    component_id: Optional[str] = None
    component_name: Optional[str] = None
    fault_code: Optional[str] = None
    fault_symptom: Optional[str] = None
    root_cause: Optional[str] = None
    repair_action: Optional[str] = None
    safety_requirement: Optional[str] = None
    spare_part_no: Optional[str] = None
    source_document: Optional[str] = None
    source_section: Optional[str] = None
    source_page: Optional[int] = None
    # ---- 增强字段 ----
    device_model: Optional[str] = None
    inspection_steps: List[str] = field(default_factory=list)
    prevention: Optional[str] = None
    spare_part_nos: List[str] = field(default_factory=list)
    root_cause_candidates: List[str] = field(default_factory=list)
    field_confidence: Dict[str, float] = field(default_factory=dict)
    confidence: float = 0.5
    needs_review: bool = False
    review_reasons: List[str] = field(default_factory=list)
    missing_fields: List[str] = field(default_factory=list)
    extracted_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def validate(self, critical_fields: Optional[List[str]] = None) -> "KnowledgeItem":
        """执行 14 字段完整性校验与低置信度复核标记（不编造缺失值）。

        ``critical_fields`` 用于区分知识类型：故障案例要求 14 字段齐全；
        制度/培训等参考资料则只要求来源可追溯，避免产生无意义的复核噪音。
        """
        critical = critical_fields or list(CONFIG.UNIFIED_FIELDS)
        missing: List[str] = []
        reasons: List[str] = []
        low_conf: List[str] = []
        for name in CONFIG.UNIFIED_FIELDS:
            value = getattr(self, name, None)
            if value in (None, "", []):
                setattr(self, name, None)
                missing.append(name)
            conf = self.field_confidence.get(name, 0.0 if value in (None, "", []) else 0.85)
            if value not in (None, "", []) and conf < CONFIG.REVIEW_CONFIDENCE:
                low_conf.append(name)
                reasons.append(f"字段 {name} 置信度 {conf:.2f} 低于阈值 {CONFIG.REVIEW_CONFIDENCE}")
        self.missing_fields = missing
        critical_missing = [f for f in critical if f in missing]
        if critical_missing:
            reasons.append("关键字段缺失：" + "、".join(critical_missing))
        self.needs_review = bool(low_conf or critical_missing)
        self.review_reasons = reasons
        if not self.confidence:
            self.confidence = round(max(0.0, 1 - 0.04 * len(missing) - 0.03 * len(low_conf)), 3)
        return self

    def to_dict(self) -> Dict:
        return asdict(self)
