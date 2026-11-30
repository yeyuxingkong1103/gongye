#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：数据飞轮。
         线上真实故障经人工复核、脱敏后回填 Golden Test Set，
         触发自动回归评测并验证核心指标不回退。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

# 具备复核签核权限的专家白名单（演示环境）
EXPERTS = {"专家甲", "专家乙", "专家丙"}
MAX_REGRESSION_PT = 2.0


def _now() -> str:
    """返回 UTC 秒级 ISO 时间戳。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class DataFlywheel:
    """
    数据飞轮：线上故障 → 复核 → 脱敏 → 入库 → 自动回归 → 指标不回退。

    关键设计：
      1. desensitized 必须为 True，否则拒绝入库（敏感数据零容忍）；
      2. reviewer 必须在专家白名单，人工签核不可绕过；
      3. 入库后版本自动递增，保留历史版本记录；
      4. 回归评测与基线比对，核心指标回退>2pt 则判定不通过。
    """

    def __init__(self, golden_path: str = "golden_test_set.jsonl",
                 audit_path: str = "flywheel_audit.jsonl") -> None:
        """
        初始化数据飞轮。

        :param golden_path: Golden Test Set 路径
        :param audit_path: 操作审计日志路径
        """
        self.golden_path = Path(golden_path)
        self.audit_path = Path(audit_path)
        self.audit: list[dict[str, Any]] = []
        self._load_audit()

    # -------------------- 脱敏与入库 --------------------
    @staticmethod
    def desensitize(text: str) -> str:
        """
        对文本做确定性脱敏：设备编号、手机号、IP、人名泛化。

        :param text: 原始文本
        :return: 脱敏后文本
        """
        out = re.sub(r"\bE-\d{2,5}\b", "E-XXX", text)          # 设备编号
        out = re.sub(r"\b1[3-9]\d{9}\b", "1XXXXXXXXXX", out)   # 手机号
        out = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}\b", "X.X.X.X", out)  # IP
        out = re.sub(r"[\u4e00-\u9fa5]工", "某工", out)        # 人名（张工→某工）
        return out

    def ingest(self, source_trace_id: str, reviewer: str, desensitized: bool,
               sample: dict[str, Any], expert_signed: bool = False) -> dict[str, Any]:
        """
        将线上故障样本复核脱敏后入库，并递增数据集版本。

        :param source_trace_id: 来源线上 Trace ID
        :param reviewer: 复核人，须在专家白名单
        :param desensitized: 是否已脱敏，必须为 True
        :param sample: 新增 Golden 样本（query / ground_truth / query_metadata）
        :param expert_signed: 是否专家签核
        :return: {dataset_version, added, desensitized_query}
        :raises ValueError: 未脱敏 / 复核人无权限 / 样本缺字段 / 重复样本
        """
        if not desensitized:
            raise ValueError("未脱敏数据禁止入库（数据飞轮红线）")
        if reviewer not in EXPERTS:
            raise ValueError(f"复核人无专家权限: {reviewer}")
        if "query" not in sample or "ground_truth" not in sample:
            raise ValueError("样本必须包含 query 与 ground_truth")

        records = self._load_records()
        existing = {r.get("query") for r in records}
        clean_query = self.desensitize(sample["query"])
        if clean_query in existing:
            raise ValueError("样本重复，已存在相同 query")

        gt = sample["ground_truth"]
        clean_gt = {k: (self.desensitize(v) if isinstance(v, str) else v)
                    for k, v in gt.items()}
        records.append({
            "test_id": f"GOLDEN-FW-{len(records) + 1:04d}",
            "category": sample.get("category", "线上飞轮回流"),
            "query": clean_query,
            "query_metadata": sample.get("query_metadata", {}),
            "ground_truth": clean_gt,
            "source_trace_id": source_trace_id,
            "reviewer": reviewer,
            "expert_signed": expert_signed,
            "created_at": _now(),
        })
        self.golden_path.parent.mkdir(parents=True, exist_ok=True)
        with self.golden_path.open("w", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

        version = self._bump_version(records)
        entry = {"ts": _now(), "action": "ingest", "source_trace_id": source_trace_id,
                 "reviewer": reviewer, "dataset_version": version, "added": 1}
        self.audit.append(entry)
        self._save_audit()
        return {"dataset_version": version, "added": 1,
                "desensitized_query": clean_query, "audit": entry}

    # -------------------- 回归评测 --------------------
    def run_regression(self, eval_fn: Callable[[], dict[str, Any]],
                       baseline: dict[str, float]) -> dict[str, Any]:
        """
        触发自动回归评测并比对基线。

        :param eval_fn: 无参函数，执行评测并返回含 metrics 的报告
        :param baseline: 基线指标字典
        :return: {metrics_no_regression, deltas, report_id}
        """
        report = eval_fn()
        current = report.get("metrics", report.get("rag", {}).get("metrics", {}))
        deltas = {k: round((current.get(k, 0.0) - baseline.get(k, 0.0)) * 100, 2)
                  for k in set(current) | set(baseline)}
        no_regression = all(v >= -MAX_REGRESSION_PT for v in deltas.values())
        entry = {"ts": _now(), "action": "regression",
                 "metrics_no_regression": no_regression, "deltas": deltas}
        self.audit.append(entry)
        self._save_audit()
        return {"metrics_no_regression": no_regression, "deltas": deltas,
                "report_id": report.get("report_id", "REGRESSION-LOCAL"),
                "audit": entry}

    # -------------------- 内部辅助 --------------------
    def _load_records(self) -> list[dict[str, Any]]:
        """内部：读取 Golden Test Set。"""
        if not self.golden_path.exists():
            return []
        with self.golden_path.open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    @staticmethod
    def _bump_version(records: list[dict[str, Any]]) -> str:
        """内部：基于样本数量生成单调递增的版本号。"""
        major = 2 + len(records) // 100
        minor = len(records) % 100
        return f"GOLDEN-v{major}.{minor}"

    def _load_audit(self) -> None:
        """内部：加载审计日志。"""
        if self.audit_path.exists():
            with self.audit_path.open(encoding="utf-8") as fh:
                self.audit = [json.loads(line) for line in fh if line.strip()]

    def _save_audit(self) -> None:
        """内部：持久化审计日志（只追加本次新增条目）。"""
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("w", encoding="utf-8") as fh:
            for entry in self.audit:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
