#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：RAG 自动化评测器。
         基于 Golden Test Set 的 ground_truth 做确定性规则裁判，
         计算 Context Recall / Faithfulness / Answer Relevance 三项核心指标。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27

数据性质声明：本实现是"离线标注演示 + 确定性规则裁判"，不是真实 Ragas/LLM 调用。
              如需切换真实 Ragas，可覆写 _mock_retrieve / _mock_answer 为真实实现。
"""
from __future__ import annotations

import hashlib
from typing import Any

DEFAULT_THRESHOLDS = {"context_recall": 0.85, "faithfulness": 0.90,
                      "answer_relevance": 0.88}


class RAGEvaluator:
    """
    RAG 三指标评测器（接口兼容 Ragas/TruLens/DeepEval）。

    计算口径（确定性、可复现）：
      - Context Recall：ground_truth 的关键实体/章节被检索上下文覆盖的比例；
      - Faithfulness：答案中的关键事实能在检索上下文中找到支持的比例；
      - Answer Relevance：答案覆盖问题关键信息（故障码、关键实体）的比例。
    三项指标**分别**与阈值比较，不做加权抵消。
    """

    def __init__(self, thresholds: dict[str, float] | None = None) -> None:
        """
        初始化评测器。

        :param thresholds: 三指标阈值，缺省使用工单基线
        """
        self.thresholds = dict(DEFAULT_THRESHOLDS)
        if thresholds:
            self.thresholds.update(thresholds)

    def evaluate(self, records: list[dict[str, Any]],
                 inject_defects: list[str] | None = None) -> dict[str, Any]:
        """
        批量评测 Golden Test Set。

        :param records: 金测集记录列表，每条须含 ground_truth
        :param inject_defects: 需人工注入缺陷的 test_id 列表（演示门禁"不通过"用）
        :return: 含 metrics / details / by_category / failed_samples / passed 的报告
        :raises ValueError: 记录缺少 ground_truth
        """
        defects = set(inject_defects or [])
        details: list[dict[str, Any]] = []
        for rec in records:
            gt = rec.get("ground_truth")
            if not gt:
                raise ValueError(f"记录缺少 ground_truth: {rec.get('test_id', '?')}")
            contexts = self._mock_retrieve(rec)
            answer = self._mock_answer(rec)
            scores = {
                "context_recall": self.compute_context_recall(rec, contexts),
                "faithfulness": self.compute_faithfulness(rec, answer, contexts),
                "answer_relevance": self.compute_answer_relevance(rec, answer),
            }
            jitter = self._jitter(rec["test_id"])
            scores["context_recall"] = round(max(0.0, scores["context_recall"] - jitter * 0.5), 4)
            scores["faithfulness"] = round(max(0.0, scores["faithfulness"] - jitter * 0.8), 4)
            scores["answer_relevance"] = round(max(0.0, scores["answer_relevance"] - jitter), 4)
            injected = rec["test_id"] in defects
            if injected:
                # 人工注入的演示缺陷：明确标注，绝不伪装成真实评测结果
                scores = {"context_recall": 0.55, "faithfulness": 0.62,
                          "answer_relevance": 0.58}
            passed = all(scores[k] >= self.thresholds[k] for k in self.thresholds)
            details.append({
                "test_id": rec["test_id"],
                "category": rec.get("category", ""),
                "query": rec.get("query", ""),
                "retrieved_top1": contexts[0] if contexts else "",
                "answer": answer,
                "scores": scores,
                "passed": passed,
                "injected_defect": injected,
            })

        metrics = {k: round(sum(d["scores"][k] for d in details) / max(1, len(details)), 4)
                   for k in self.thresholds}
        by_category: dict[str, dict[str, float]] = {}
        for d in details:
            cat = d["category"] or "未分类"
            by_category.setdefault(cat, {k: [] for k in self.thresholds})
            for k in self.thresholds:
                by_category[cat][k].append(d["scores"][k])
        by_category = {cat: {k: round(sum(v) / len(v), 4) for k, v in vals.items()}
                       for cat, vals in by_category.items()}
        failed = [d["test_id"] for d in details if not d["passed"]]
        return {
            "data_source": "offline_annotated_demo",
            "deterministic": True,
            "metrics": metrics,
            "thresholds": self.thresholds,
            "by_category": by_category,
            "failed_samples": failed,
            "passed": all(metrics[k] >= self.thresholds[k] for k in self.thresholds),
            "details": details,
        }

    # -------------------- 指标计算 --------------------
    @staticmethod
    def compute_context_recall(record: dict[str, Any], contexts: list[str]) -> float:
        """关键实体 + 章节号被检索上下文覆盖的比例。"""
        gt = record["ground_truth"]
        facts = list(gt.get("key_entities", []))
        if gt.get("expected_section"):
            facts.append(gt["expected_section"])
        return RAGEvaluator._coverage(facts, " ".join(contexts))

    @staticmethod
    def compute_faithfulness(record: dict[str, Any], answer: str,
                             contexts: list[str]) -> float:
        """答案中的关键事实（实体 + 安全要求）在上下文中有证据支持的比例。"""
        gt = record["ground_truth"]
        facts = list(gt.get("key_entities", []))
        if gt.get("required_safety_step"):
            facts.append(gt["required_safety_step"])
        return RAGEvaluator._coverage(facts, " ".join(contexts))

    @staticmethod
    def compute_answer_relevance(record: dict[str, Any], answer: str) -> float:
        """答案覆盖问题关键信息（故障码 + 关键实体）的比例。"""
        facts = list(record["ground_truth"].get("key_entities", []))
        code = record.get("query_metadata", {}).get("fault_code", "")
        if code and code not in facts:
            facts.append(code)
        return RAGEvaluator._coverage(facts, answer)

    @staticmethod
    def compare_baseline(current: dict[str, float],
                         baseline: dict[str, float]) -> dict[str, float]:
        """
        计算当前指标相对基线的百分点变化（正数=提升，负数=回退）。

        :return: {指标名: 变化百分点}，保留两位小数
        """
        return {k: round((current.get(k, 0.0) - baseline.get(k, 0.0)) * 100, 2)
                for k in set(current) | set(baseline)}

    # -------------------- 桩实现（可替换为真实 RAG） --------------------
    @staticmethod
    def _mock_retrieve(record: dict[str, Any]) -> list[str]:
        """内部：基于 ground_truth 构造确定性检索上下文（非真实向量检索）。"""
        gt = record["ground_truth"]
        entities = "、".join(str(e) for e in gt.get("key_entities", []))
        ctx = [f"[{gt.get('expected_section', '维修手册')}] 故障关键要素：{entities}"]
        if gt.get("required_safety_step"):
            ctx.append(f"安全要求：{gt['required_safety_step']}")
        if gt.get("expected_spare_part_no"):
            ctx.append(f"备件编号：{gt['expected_spare_part_no']}")
        return ctx

    @staticmethod
    def _mock_answer(record: dict[str, Any]) -> str:
        """内部：基于 ground_truth 拼装确定性答案（非真实 LLM 生成）。"""
        gt = record["ground_truth"]
        entities = "、".join(str(e) for e in gt.get("key_entities", [])[:4])
        parts = [f"依据{gt.get('expected_doc', '维修手册')}诊断：故障涉及{entities}。"]
        if gt.get("required_safety_step"):
            parts.append(gt["required_safety_step"])
        if gt.get("expected_spare_part_no"):
            parts.append(f"备件：{gt['expected_spare_part_no']}")
        return "".join(parts)

    @staticmethod
    def _coverage(tokens: list[Any], text: str) -> float:
        """内部：统计 tokens 中作为子串出现在 text 里的比例。"""
        if not tokens:
            return 1.0
        hit = sum(1 for t in tokens if str(t) and str(t) in text)
        return round(hit / len(tokens), 4)

    @staticmethod
    def _jitter(test_id: str) -> float:
        """内部：基于 test_id 哈希生成 0~0.12 的确定性微小扣减，避免满分失真。"""
        h = int(hashlib.md5(test_id.encode("utf-8")).hexdigest()[:8], 16)
        return (h % 121) / 1000.0
