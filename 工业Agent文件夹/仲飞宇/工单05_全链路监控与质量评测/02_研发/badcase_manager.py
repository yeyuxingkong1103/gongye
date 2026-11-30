#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：Badcase 管理与治理闭环。
         实现四级严重度(P0~P3) × 六类缺陷的代码化分类，
         绑定原始 Trace 与原始证据，AI 仅作假设标注，跟踪 Git Issue 闭环。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 四级严重度（工单原文定义）
SEVERITIES = ("P0", "P1", "P2", "P3")
SEVERITY_DESC = {
    "P0": "人身安全/危险操作/安全规则绕过",
    "P1": "严重误诊/重大设备损坏/错误派工",
    "P2": "影响准确率/效率/工单完整性",
    "P3": "一般回答质量/格式/非关键性能",
}
# 六类缺陷（工单原文定义）
DEFECT_TYPES = ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION",
                "HALLUCINATION", "TOOL_FAILURE", "SAFETY_VIOLATION")
# 治理闭环状态机
STATUS_FLOW = ("DISCOVERED", "ANALYZED", "FIXED", "RETESTED", "CLOSED", "REOPENED")


def _now() -> str:
    """返回 UTC 秒级 ISO 时间戳。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class BadcaseManager:
    """
    Badcase 管理器：发现 → 分析 → 修复 → 复测 → 关闭 的完整闭环。

    关键设计：
      1. 每条 Badcase 必须关联 trace_id，并保留原始 evidence 快照；
      2. AI 归因写入 ai_analysis 时强制 is_hypothesis=true，绝不覆盖 evidence；
      3. 复测失败自动 REOPENED，避免"假闭环"；
      4. Git Issue URL 记录到记录中，形成可追溯的治理工单。
    """

    def __init__(self, store_path: str = "badcases.jsonl", tracer: Any = None) -> None:
        """
        初始化管理器。

        :param store_path: Badcase 落盘路径（jsonl）
        :param tracer: 可选 Tracer 实例，用于校验 trace_id 是否真实存在
        """
        self.store_path = Path(store_path)
        self.tracer = tracer
        self.cases: dict[str, dict[str, Any]] = {}
        self._load()

    # -------------------- 发现与分类 --------------------
    def report(self, trace_id: str, severity: str, defect_type: str,
               title: str, query: str, evidence: dict[str, Any],
               ai_analysis: dict[str, Any] | None = None,
               reporter: str = "eval_gate") -> dict[str, Any]:
        """
        上报一条 Badcase，自动完成四级六类校验与 Trace 关联。

        :param trace_id: 关联原始 Trace ID
        :param severity: P0/P1/P2/P3
        :param defect_type: 六类缺陷枚举之一
        :param title: 一句话问题描述
        :param query: 触发问题的原始用户问题
        :param evidence: 原始证据快照（不得由 AI 改写）
        :param ai_analysis: AI 辅助归因候选（可选）
        :param reporter: 上报人
        :return: 新建的 Badcase 字典
        :raises ValueError: 严重度/缺陷类型非法，或 evidence 为空
        :raises KeyError: 提供了 tracer 但 trace_id 不存在
        """
        if severity not in SEVERITIES:
            raise ValueError(f"非法严重度: {severity}，可选 {SEVERITIES}")
        if defect_type not in DEFECT_TYPES:
            raise ValueError(f"非法缺陷类型: {defect_type}，可选 {DEFECT_TYPES}")
        if not evidence:
            raise ValueError("证据 evidence 不能为空，禁止无证据上报")
        if self.tracer is not None:
            self.tracer.get_trace(trace_id)  # 不存在会抛 KeyError
        for case in self.cases.values():
            if case["trace_id"] == trace_id and case["defect_type"] == defect_type:
                raise ValueError(f"重复上报: trace_id={trace_id}, defect_type={defect_type}")

        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        seq = sum(1 for c in self.cases.values() if c["badcase_id"].startswith(f"BC-{today}")) + 1
        badcase_id = f"BC-{today}-{seq:04d}"
        case = {
            "badcase_id": badcase_id,
            "trace_id": trace_id,
            "severity": severity,
            "severity_desc": SEVERITY_DESC[severity],
            "defect_type": defect_type,
            "title": title,
            "query": query,
            "evidence": evidence,          # 原始证据，全程只读保留
            "ai_analysis": None,
            "status": "DISCOVERED",
            "reporter": reporter,
            "git_issue_url": "",
            "fix_note": "",
            "retest": None,
            "created_at": _now(),
        }
        self.cases[badcase_id] = case
        if ai_analysis:
            self.attach_ai_analysis(badcase_id, **ai_analysis)
        self._save()
        return case

    # -------------------- 分析与闭环 --------------------
    def attach_ai_analysis(self, badcase_id: str, hypotheses: list[str],
                           suggested_stage: str = "") -> dict[str, Any]:
        """
        附加 AI 辅助归因。强制标记 is_hypothesis=true，且不触碰原始证据。

        :param badcase_id: 目标 Badcase
        :param hypotheses: 可能原因候选列表（未经人工确认）
        :param suggested_stage: AI 判定的疑似出错阶段
        :return: 更新后的 Badcase
        """
        case = self._get(badcase_id)
        case["ai_analysis"] = {
            "is_hypothesis": True,          # 关键：明确这是假设，不是事实
            "hypotheses": list(hypotheses),
            "suggested_stage": suggested_stage,
            "note": "AI辅助分析仅供参考；结论以人工复核与原始证据为准，禁止编造原因。",
        }
        if case["status"] == "DISCOVERED":
            case["status"] = "ANALYZED"
        self._save()
        return case

    def link_git_issue(self, badcase_id: str, issue_url: str) -> dict[str, Any]:
        """绑定 Git Issue，用于"发现-分析-修复-复测-关闭"闭环追踪。"""
        case = self._get(badcase_id)
        if not issue_url.startswith("http"):
            raise ValueError("issue_url 必须是 http(s) 链接")
        case["git_issue_url"] = issue_url
        self._save()
        return case

    def mark_fixed(self, badcase_id: str, fix_note: str) -> dict[str, Any]:
        """记录修复措施（Prompt/代码/知识库变更说明）。"""
        case = self._get(badcase_id)
        if not fix_note.strip():
            raise ValueError("修复说明不能为空")
        case["fix_note"] = fix_note
        case["status"] = "FIXED"
        self._save()
        return case

    def retest(self, badcase_id: str, passed: bool, retest_trace_id: str = "",
               note: str = "") -> dict[str, Any]:
        """
        用原问题复测并记录结论。失败时状态回到 REOPENED，防止假闭环。

        :param badcase_id: 目标 Badcase
        :param passed: 复测是否通过
        :param retest_trace_id: 复测产生的新 Trace ID
        :param note: 复测说明
        """
        case = self._get(badcase_id)
        case["retest"] = {"passed": passed, "trace_id": retest_trace_id,
                          "note": note, "retested_at": _now()}
        case["status"] = "RETESTED" if passed else "REOPENED"
        self._save()
        return case

    def close(self, badcase_id: str) -> dict[str, Any]:
        """关闭 Badcase；仅允许复测通过的案例关闭。"""
        case = self._get(badcase_id)
        if not case["retest"] or not case["retest"]["passed"]:
            raise ValueError("复测未通过，禁止关闭 Badcase")
        case["status"] = "CLOSED"
        case["closed_at"] = _now()
        self._save()
        return case

    # -------------------- 查询与报告 --------------------
    def list_cases(self, severity: str | None = None, defect_type: str | None = None,
                   status: str | None = None) -> list[dict[str, Any]]:
        """按严重度/缺陷类型/状态组合筛选 Badcase。"""
        out = []
        for c in self.cases.values():
            if severity and c["severity"] != severity:
                continue
            if defect_type and c["defect_type"] != defect_type:
                continue
            if status and c["status"] != status:
                continue
            out.append(c)
        return out

    def governance_report(self) -> dict[str, Any]:
        """输出 Badcase 治理报告：分布统计、闭环率、证据完整性。"""
        all_cases = list(self.cases.values())
        sev = Counter(c["severity"] for c in all_cases)
        defect = Counter(c["defect_type"] for c in all_cases)
        closed = sum(1 for c in all_cases if c["status"] == "CLOSED")
        return {
            "total": len(all_cases),
            "by_severity": {s: sev.get(s, 0) for s in SEVERITIES},
            "by_defect_type": {d: defect.get(d, 0) for d in DEFECT_TYPES},
            "closed": closed,
            "closure_rate": round(closed / max(1, len(all_cases)), 4),
            "evidence_intact": all(bool(c["evidence"]) for c in all_cases),
            "ai_hypothesis_only": all(
                c["ai_analysis"] is None or c["ai_analysis"]["is_hypothesis"] is True
                for c in all_cases),
            "cases": all_cases,
        }

    def _get(self, badcase_id: str) -> dict[str, Any]:
        """内部：按 ID 取 Badcase。"""
        if badcase_id not in self.cases:
            raise KeyError(f"Badcase 不存在: {badcase_id}")
        return self.cases[badcase_id]

    def _save(self) -> None:
        """内部：覆盖写入 jsonl。"""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.store_path.open("w", encoding="utf-8") as fh:
            for case in self.cases.values():
                fh.write(json.dumps(case, ensure_ascii=False) + "\n")

    def _load(self) -> None:
        """内部：从 jsonl 恢复历史 Badcase。"""
        if not self.store_path.exists():
            return
        with self.store_path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    case = json.loads(line)
                    self.cases[case["badcase_id"]] = case
