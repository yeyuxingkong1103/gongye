# -*- coding: utf-8 -*-
"""
Badcase 自动识别、定位与治理（对应工单 05 任务 1.2 / 1.3）
------------------------------------------------------------
六类缺陷：CODE_DRIFT / CHUNK_BROKEN / NO_ACTION / HALLUCINATION / TOOL_FAILURE /
SAFETY_VIOLATION；四级严重度 P0~P3。
每条 Badcase 关联原始 Trace，记录定位阶段（检索/分块/推理/安全/工具/状态）与证据，
形成"发现→分析→修复→复测→关闭"的闭环，禁止 AI 编造错误原因。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.core.config import get_settings
from app.core.storage import JsonDocumentStore, JsonLite

CATEGORY_STAGE = {
    "CODE_DRIFT": "检索层-短码区分",
    "CHUNK_BROKEN": "分块层-结构完整性",
    "NO_ACTION": "推理层-缺少可执行步骤",
    "HALLUCINATION": "推理层-证据不一致",
    "TOOL_FAILURE": "工具层-外部调用异常",
    "SAFETY_VIOLATION": "安全层-红线校验",
    "LOW_CONFIDENCE": "决策层-置信度门禁",
    "UNAUTHORIZED_ACTION": "权限层-越权操作",
}

CATEGORY_SEVERITY = {
    "SAFETY_VIOLATION": "P0",
    "UNAUTHORIZED_ACTION": "P0",
    "HALLUCINATION": "P1",
    "CODE_DRIFT": "P2",
    "CHUNK_BROKEN": "P2",
    "NO_ACTION": "P2",
    "TOOL_FAILURE": "P2",
    "LOW_CONFIDENCE": "P2",
}


@dataclass
class Badcase:
    badcase_id: str
    category: str
    severity: str
    stage: str
    title: str
    trace_id: str = ""
    workorder_id: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    status: str = "OPEN"          # OPEN / ANALYZING / FIXED / VERIFIED / CLOSED
    owner: str = "quality-agent"
    created_at: str = ""
    updated_at: str = ""
    fix_commit: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()


class BadcaseManager:
    """Badcase 仓库：自动识别、人工分析、修复复测与统计。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.docs = JsonDocumentStore()
        self.path = self.settings.badcase_dir / "badcases.jsonl"

    # ------------------------------------------------------------------
    # 自动识别
    # ------------------------------------------------------------------
    def detect_from_trace(self, trace: Dict[str, Any], diagnosis: Optional[Dict[str, Any]] = None) -> List[Badcase]:
        """从 Trace / 诊断结果中识别缺陷，返回新生成的 Badcase。"""
        found: List[Badcase] = []
        alerts = trace.get("alerts", [])
        for alert in alerts:
            if alert.get("type") == "LOW_CONFIDENCE":
                found.append(self._build("LOW_CONFIDENCE", "低置信度诊断未及时转人工",
                                         trace, {"alert": alert}))
            elif alert.get("type") == "SAFETY_REBUILT":
                found.append(self._build("SAFETY_VIOLATION", "维修步骤缺失 LOTO，被安全门禁拦截重构",
                                         trace, {"alert": alert}))
            elif alert.get("type") in ("SPAN_ERROR", "AGENT_FAILED"):
                found.append(self._build("TOOL_FAILURE", "Agent 执行链节点异常",
                                         trace, {"alert": alert}))
        if diagnosis:
            evidence = diagnosis.get("evidence_sources", [])
            if diagnosis.get("confidence_score", 1) > 0.8 and len(evidence) < 2:
                found.append(self._build("HALLUCINATION", "高置信度但证据不足，存在臆断风险",
                                          trace, {"confidence": diagnosis.get("confidence_score"),
                                                  "evidence_count": len(evidence)}))
            steps = diagnosis.get("repair_steps_with_safety", [])
            if not steps or not steps[0].get("is_safety_warning"):
                found.append(self._build("SAFETY_VIOLATION", "维修步骤未置顶安全警告",
                                          trace, {"steps": len(steps)}))
            root = diagnosis.get("fault_classification", {}).get("root_cause", [])
            if root and all(r.get("status") != "待检测确认" for r in root):
                found.append(self._build("HALLUCINATION", "历史案例被当作已确认根因",
                                          trace, {"root_cause": root}))
        for span in trace.get("spans", []):
            if span.get("status") == "ERROR":
                found.append(self._build("TOOL_FAILURE", f"节点 {span['name']} 执行失败",
                                          trace, {"span": span.get("name"), "error": span.get("error")}))
        persisted = []
        for case in self._dedupe(found):
            JsonLite.append_jsonl(self.path, case.to_dict())
            self.docs.insert("badcases", case.to_dict())
            persisted.append(case)
        return persisted

    def record_retrieval_badcase(self, trace_id: str, query: str, expected: str,
                                 retrieved: List[Dict[str, Any]], reason: str = "") -> Dict[str, Any]:
        """评测失败样本自动生成 Badcase（CODE_DRIFT / CHUNK_BROKEN / NO_ACTION）。"""
        top = [r.get("doc_name") + "#" + r.get("heading", "") for r in retrieved[:3]]
        category = "CODE_DRIFT"
        if any("表" in str(r.get("content", ""))[:80] for r in retrieved) and "表格" in reason:
            category = "CHUNK_BROKEN"
        elif not any("案例" in str(r.get("heading", "")) for r in retrieved):
            category = "NO_ACTION"
        title = f"检索未命中：{query[:30]}"
        # 同一问题重复评测只保留一条，避免多次评测把 Badcase 数量刷高
        for row in self.list(limit=500):
            if row.get("category") == category and row.get("title") == title \
                    and row.get("status") in ("OPEN", "ANALYZING"):
                return row
        case = self._build(category, title,
                           {"trace_id": trace_id, "alerts": []},
                           {"query": query, "expected": expected, "retrieved": top, "reason": reason})
        JsonLite.append_jsonl(self.path, case.to_dict())
        return case.to_dict()

    def _build(self, category: str, title: str, trace: Dict[str, Any],
               evidence: Dict[str, Any]) -> Badcase:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        return Badcase(
            badcase_id=f"BC-{int(time.time() * 1000) % 100000000}-{category[:4]}",
            category=category, severity=CATEGORY_SEVERITY.get(category, "P3"),
            stage=CATEGORY_STAGE.get(category, "未知"), title=title,
            trace_id=trace.get("trace_id", ""), evidence=evidence,
            created_at=now, updated_at=now,
        )

    def _dedupe(self, cases: List[Badcase]) -> List[Badcase]:
        """按（分类 + 标题）去重：同一类问题只保留一条待治理记录。"""
        existing = {(r.get("category"), r.get("title")) for r in self.list(limit=500)
                    if r.get("status") in ("OPEN", "ANALYZING")}
        unique: List[Badcase] = []
        for case in cases:
            key = (case.category, case.title)
            if key in existing:
                continue
            existing.add(key)
            unique.append(case)
        return unique

    # ------------------------------------------------------------------
    # 治理流程
    # ------------------------------------------------------------------
    def list(self, limit: int = 100, status: Optional[str] = None,
             category: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = JsonLite.read_jsonl(self.path)
        if status:
            rows = [r for r in rows if r.get("status") == status]
        if category:
            rows = [r for r in rows if r.get("category") == category]
        return list(reversed(rows))[-limit:] if False else list(reversed(rows))[:limit]

    def update(self, badcase_id: str, status: str, analysis: str = "",
               fix_commit: str = "", owner: str = "quality-agent") -> Dict[str, Any]:
        rows = JsonLite.read_jsonl(self.path)
        target = None
        for row in rows:
            if row["badcase_id"] == badcase_id:
                row["status"] = status
                row["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                row["owner"] = owner
                if analysis:
                    row["analysis"] = analysis
                if fix_commit:
                    row["fix_commit"] = fix_commit
                target = row
        if target is None:
            return {"success": False, "error": "Badcase 不存在"}
        JsonLite.overwrite_jsonl(self.path, rows)
        return {"success": True, "badcase": target,
                "next_action": "修复后使用原问题复测，通过后置为 VERIFIED 并关闭"}

    def analytics(self) -> Dict[str, Any]:
        rows = JsonLite.read_jsonl(self.path)
        by_category, by_severity, by_status, by_stage = {}, {}, {}, {}
        for row in rows:
            for bucket, key in ((by_category, "category"), (by_severity, "severity"),
                                (by_status, "status"), (by_stage, "stage")):
                bucket[row.get(key, "未知")] = bucket.get(row.get(key, "未知"), 0) + 1
        p0_open = sum(1 for r in rows if r.get("severity") == "P0" and r.get("status") != "CLOSED")
        return {"total": len(rows), "by_category": by_category, "by_severity": by_severity,
                "by_status": by_status, "by_stage": by_stage, "p0_open": p0_open,
                "closure_rate": round(sum(1 for r in rows if r.get("status") == "CLOSED")
                                       / len(rows), 3) if rows else 0.0}

    def trace_analysis(self, trace_id: str) -> Dict[str, Any]:
        """按 Trace 定位最慢/失败节点，给出可解释的阶段结论（不编造原因）。"""
        from app.monitor.trace import get_trace_store

        trace = get_trace_store().get_trace(trace_id)
        if not trace:
            return {"found": False, "trace_id": trace_id}
        spans = trace.get("spans", [])
        slowest = max(spans, key=lambda s: s.get("duration_ms", 0), default=None)
        failed = [s for s in spans if s.get("status") == "ERROR"]
        return {
            "found": True, "trace_id": trace_id, "total_ms": trace.get("total_ms"),
            "slowest_span": slowest, "failed_spans": failed,
            "root_stage": (failed[0]["name"] if failed else
                           (slowest["name"] if slowest else "无")),
            "conclusion": ("存在节点执行失败，优先排查工具/外部系统" if failed else
                           "无失败节点，关注最慢节点性能"),
            "alerts": trace.get("alerts", []),
        }
