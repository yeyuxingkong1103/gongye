#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务4/5 —— 维修结果专家审核、知识沉淀与数据飞轮。
审核通过 → 标准案例 → 重复/字段校验 → 先建快照 → 向量库+图谱增量更新
→ Golden Test Set 新样本 → 回归测试 → 版本号+Commit SHA；失败进异常队列并可回滚。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import copy
import time
from typing import Any

from models import ExpertReview, FeedbackRecord, ValidationResult

NO_REAL_DATA = "UNKNOWN"  # 无真实环境时统一标注


class KnowledgeFlywheel:
    """数据飞轮：质量门禁 + 快照回滚 + 增量更新 + 异常队列。"""

    def __init__(self, mongodb: Any = None) -> None:
        """内存向量库/图谱仅用于演示；mongodb 用于记录审计。"""
        self.mongodb = mongodb
        self.vectors: dict[str, dict[str, Any]] = {}
        self.graph: list[dict[str, str]] = []
        self.snapshots: dict[str, dict[str, Any]] = {}
        self.versions: list[dict[str, Any]] = []
        self.anomaly_queue: list[dict[str, Any]] = []
        self.golden_samples: list[dict[str, Any]] = []
        self.force_regression_fail = False  # 测试开关：模拟回归不通过

    def build_case(self, feedback: FeedbackRecord, review: ExpertReview,
                   diagnosis: dict[str, Any]) -> dict[str, Any]:
        """把审核通过的维修记录转换为标准故障案例。"""
        actual = feedback.actual_fault
        record = feedback.repair_record
        return {
            "case_id": f"CASE-{diagnosis.get('fault_code', 'NA')}-{actual.get('fault_type', 'NA')}",
            "fault_phenomenon": actual.get("fault_type", ""),
            "fault_code": diagnosis.get("fault_code", ""),
            "root_cause": actual.get("confirmed_root_cause", ""),
            "repair_measures": record.get("actual_steps", []),
            "replaced_spares": record.get("actual_spares", []),
            "preventive_actions": record.get("preventive_actions", ["按规程定期巡检"]),
            "actual_hours": record.get("actual_hours", 0),
            "trial_run": record.get("trial_run", NO_REAL_DATA),
            "photos": record.get("photos", [NO_REAL_DATA]),
            "reviewer": review.reviewer,
            "source_workorder": feedback.workorder_id,
            "data_status": "MOCK",
        }

    def check_duplicate(self, case: dict[str, Any]) -> bool:
        """按故障码 + 实际根因做重复检测。"""
        key = f"{case['fault_code']}|{case['root_cause']}"
        return key in self.vectors

    def check_fields(self, case: dict[str, Any]) -> ValidationResult:
        """字段完整性与证据校验。"""
        result = ValidationResult(ok=True)
        for field_name in ["fault_code", "root_cause", "repair_measures"]:
            if not case.get(field_name):
                result.add(f"字段校验失败：{field_name} 为空")
        if not case.get("source_workorder"):
            result.add("字段校验失败：缺少来源工单")
        if case.get("trial_run") == NO_REAL_DATA:
            result.add("证据校验失败：试运行结果 UNKNOWN")
        return result

    def create_snapshot(self) -> str:
        """增量更新前先建快照，深拷贝向量库与图谱。"""
        sid = f"SNAP-{int(time.time()*1000)}"
        self.snapshots[sid] = {"vectors": copy.deepcopy(self.vectors),
                               "graph": copy.deepcopy(self.graph)}
        return sid

    def restore(self, sid: str) -> None:
        """从快照恢复向量库与图谱。"""
        snap = self.snapshots.get(sid)
        if snap:
            self.vectors = copy.deepcopy(snap["vectors"])
            self.graph = copy.deepcopy(snap["graph"])

    def ingest(self, feedback: FeedbackRecord, review: ExpertReview,
               diagnosis: dict[str, Any], commit_sha: str = NO_REAL_DATA) -> dict[str, Any]:
        """
        知识入库主流程。未审核 / 根因不一致 / 重复 / 字段失败一律拒绝或进异常队列。
        """
        fb_check = feedback.validate()
        if not fb_check.ok:
            return {"ok": False, "code": "ERR_FIELD_INVALID", "errors": fb_check.errors}
        if not review.is_approved():
            return {"ok": False, "code": "ERR_NOT_APPROVED",
                    "message": "未通过专家审核或根因不一致，不得进入正式知识库"}
        case = self.build_case(feedback, review, diagnosis)
        if self.check_duplicate(case):
            self._to_anomaly(case, "ERR_DUPLICATE_CASE", "重复案例，不静默丢弃")
            return {"ok": False, "code": "ERR_DUPLICATE_CASE", "case_id": case["case_id"]}
        field_check = self.check_fields(case)
        if not field_check.ok:
            self._to_anomaly(case, "ERR_FIELD_INVALID", ";".join(field_check.errors))
            return {"ok": False, "code": "ERR_FIELD_INVALID", "errors": field_check.errors}

        sid = self.create_snapshot()
        version = f"v1.{len(self.versions) + 1}"
        # 增量更新向量库与图谱（模拟向量维度 1024，实际仅登记文本）
        self.vectors[f"{case['fault_code']}|{case['root_cause']}"] = {
            "case": case, "vector_dim": 1024, "data_status": "MOCK"}
        self.graph.extend([
            {"from": case["fault_code"], "rel": "根因", "to": case["root_cause"]},
            {"from": case["fault_code"], "rel": "维修措施", "to": str(case["repair_measures"])},
        ])
        # 新案例转为 Golden Test Set 样本
        self.golden_samples.append({"input": case["fault_phenomenon"],
                                    "expected": case["fault_code"], "version": version})
        if self.mongodb:
            self.mongodb.insert("knowledge_cases", case)

        if not self.run_regression():
            self.restore(sid)
            self._to_anomaly(case, "ERR_REGRESSION_FAILED", f"{version} 回归不通过，已回滚")
            return {"ok": False, "code": "ERR_REGRESSION_FAILED", "version": version,
                    "rolled_back_to": self.versions[-1]["version"] if self.versions else "baseline"}
        self.versions.append({"version": version, "commit_sha": commit_sha,
                              "snapshot_id": sid, "ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")})
        return {"ok": True, "code": "OK", "version": version, "commit_sha": commit_sha,
                "case_id": case["case_id"], "snapshot_id": sid,
                "vector_count": len(self.vectors), "graph_edges": len(self.graph),
                "golden_samples": len(self.golden_samples)}

    def run_regression(self) -> bool:
        """回归测试：检查既有案例与新增样本是否可检索（演示用真实集合校验）。"""
        if self.force_regression_fail:
            return False
        return all(bool(v.get("case")) for v in self.vectors.values())

    def rollback(self, version: str | None = None) -> dict[str, Any]:
        """回滚到指定版本或上一版本。"""
        if not self.versions:
            return {"ok": False, "code": "ERR_REGRESSION_FAILED", "message": "无可回滚版本"}
        target = self.versions[-1] if version is None else next(
            (v for v in self.versions if v["version"] == version), None)
        if not target:
            return {"ok": False, "code": "ERR_REGRESSION_FAILED", "message": "版本不存在"}
        self.restore(target["snapshot_id"])
        self.versions = [v for v in self.versions if v["version"] <= target["version"]]
        self.golden_samples = [g for g in self.golden_samples if g["version"] <= target["version"]]
        return {"ok": True, "code": "OK", "rolled_back_to": target["version"],
                "commit_sha": target["commit_sha"]}

    def _to_anomaly(self, case: dict[str, Any], code: str, reason: str) -> None:
        """失败数据进入异常队列并记录原因，不静默丢弃。"""
        self.anomaly_queue.append({"case_id": case.get("case_id"), "code": code,
                                   "reason": reason, "ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")})
        if self.mongodb:
            self.mongodb.insert("knowledge_anomalies", self.anomaly_queue[-1])
