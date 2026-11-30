"""工单9（05）—— Badcase 自动识别、分类与治理。

六类缺陷（CODE_DRIFT / CHUNK_BROKEN / NO_ACTION / HALLUCINATION /
TOOL_FAILURE / SAFETY_VIOLATION）× 四级严重度（P0-P3）；每条关联原始
Trace，形成「发现—分析—修复—复测—关闭」闭环记录。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

DEFECT_TYPES = ["CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION", "HALLUCINATION",
                "TOOL_FAILURE", "SAFETY_VIOLATION"]
SEVERITIES = ["P0", "P1", "P2", "P3"]

# 缺陷 -> 默认严重度
DEFAULT_SEVERITY = {
    "SAFETY_VIOLATION": "P0", "HALLUCINATION": "P1", "TOOL_FAILURE": "P1",
    "CODE_DRIFT": "P2", "CHUNK_BROKEN": "P2", "NO_ACTION": "P3",
}


@dataclass
class Badcase:
    """一条 Badcase 记录。"""
    badcase_id: str
    defect_type: str
    severity: str
    query: str
    trace_id: str = ""
    root_cause_analysis: str = ""
    fix_commit: str = ""
    status: str = "发现"   # 发现/分析/修复/复测/关闭
    created_at: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))
    history: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def transition(self, to_status: str, note: str = "") -> None:
        """状态流转（发现→分析→修复→复测→关闭）。"""
        self.history.append({"from": self.status, "to": to_status, "note": note,
                             "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")})
        self.status = to_status


class BadcaseManager:
    """Badcase 管理与治理。"""

    def __init__(self) -> None:
        self.records: Dict[str, Badcase] = {}
        self._seq = 0

    def create(self, defect_type: str, query: str, trace_id: str = "",
               severity: Optional[str] = None, analysis: str = "") -> Badcase:
        """新建 Badcase（校验缺陷类型）。"""
        if defect_type not in DEFECT_TYPES:
            raise ValueError(f"非法缺陷类型: {defect_type}")
        self._seq += 1
        sev = severity or DEFAULT_SEVERITY.get(defect_type, "P2")
        bc = Badcase(
            badcase_id=f"BC-{self._seq:04d}", defect_type=defect_type, severity=sev,
            query=query, trace_id=trace_id, root_cause_analysis=analysis,
        )
        self.records[bc.badcase_id] = bc
        return bc

    def classify_from_result(self, query: str, hit: bool, defect: str = "",
                             safety_failed: bool = False, tool_failed: bool = False,
                             hallucination: bool = False, trace_id: str = "") -> Badcase:
        """根据评测/诊断结果自动归类。"""
        if safety_failed:
            dtype = "SAFETY_VIOLATION"
        elif tool_failed:
            dtype = "TOOL_FAILURE"
        elif hallucination:
            dtype = "HALLUCINATION"
        elif not hit and defect:
            dtype = defect if defect in DEFECT_TYPES else "NO_ACTION"
        else:
            dtype = "NO_ACTION"
        return self.create(dtype, query, trace_id=trace_id,
                           analysis=f"自动归类：hit={hit}, defect={defect}")

    def resolve(self, badcase_id: str, fix_commit: str, verified: bool = True) -> Badcase:
        """修复并复测（修复→复测→关闭）。"""
        bc = self.records[badcase_id]
        bc.fix_commit = fix_commit
        bc.transition("修复", f"commit={fix_commit}")
        bc.transition("复测", "原问题回归")
        if verified:
            bc.transition("关闭", "复测通过")
        return bc

    def stats(self) -> dict:
        """缺陷/严重度分布。"""
        by_type: Dict[str, int] = {}
        by_sev: Dict[str, int] = {}
        for bc in self.records.values():
            by_type[bc.defect_type] = by_type.get(bc.defect_type, 0) + 1
            by_sev[bc.severity] = by_sev.get(bc.severity, 0) + 1
        return {"total": len(self.records), "by_type": by_type, "by_severity": by_sev}

    def to_git_issue(self, badcase_id: str) -> str:
        """生成 Git Issue 文本（发现—分析—修复—复测—关闭）。"""
        bc = self.records[badcase_id]
        return (f"## [{bc.severity}] {bc.defect_type} - {bc.badcase_id}\n\n"
                f"- Query: {bc.query}\n- Trace: {bc.trace_id}\n"
                f"- 根因分析: {bc.root_cause_analysis or '待补充'}\n"
                f"- 修复 Commit: {bc.fix_commit or '待修复'}\n- 状态: {bc.status}\n"
                f"- 证据: 原始 Trace 已关联，禁止编造错误原因。")

    def list_open(self) -> List[dict]:
        return [bc.to_dict() for bc in self.records.values() if bc.status != "关闭"]
