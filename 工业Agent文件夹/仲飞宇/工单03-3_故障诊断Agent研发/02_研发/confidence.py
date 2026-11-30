#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块：confidence.py
用途：诊断置信度评估与决策。对应工单03-3 任务4：
     - 结合检索相关性、图谱关联、现场数据一致性和证据完整性评估
     - SCADA 数据缺失或异常降低证据等级
     - 低置信度（<0.75）进入人工审核
     - 输出置信度及计算依据（阈值须经金测集校准，非模型自报）
作者：工业设备故障智能诊断与工单管理Agent 项目组
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ConfidenceConfig:
    """置信度权重配置：各维度贡献上限（总和 1.0）。"""

    w_retrieval: float = 0.28       # 检索相关性
    w_graph: float = 0.22           # 图谱关联
    w_scada: float = 0.16           # 现场数据一致性
    w_completeness: float = 0.16    # 证据完整性
    w_code_bonus: float = 0.08      # 故障码精确匹配加成
    review_threshold: float = 0.75  # 低置信度转人工阈值
    mock_cap: float = 0.88          # MOCK 数据场景置信度封顶


class ConfidenceEvaluator:
    """置信度评估器：多维度加权 + 数据分级降权 + 人工审核决策。

    设计要点（对应工单红线）：
      - MOCK 数据对置信度贡献打折，且总分封顶 mock_cap，防止模拟数据被当成确定性结论；
      - 证据冲突（不同来源根因不一致）时降权；
      - 每个维度都写入 basis，保证输出可解释。
    """

    def __init__(self, config: ConfidenceConfig | None = None) -> None:
        """初始化评估器。

        参数：
            config: 权重配置；None 使用默认。
        """
        self.config = config or ConfidenceConfig()

    def evaluate(
        self,
        evidence: list[dict],
        graph_result: dict,
        scada_data: list[dict],
        detected_codes: list[str],
    ) -> dict:
        """计算诊断置信度及判断依据。

        参数：
            evidence: 检索证据列表（含 score / data_status）。
            graph_result: 图谱结果（含 root_causes / confidence 等）。
            scada_data: SCADA 测点列表（含 value / data_status / quality）。
            detected_codes: 识别出的故障码。
        返回：
            dict: {"score": float, "basis": str, "need_review": bool, "breakdown": {...}}
        """
        cfg = self.config
        breakdown: dict[str, float] = {}

        # 1) 检索相关性：取 Top-1 分数，按 1.2 归一化
        top = max((float(e.get("score", 0)) for e in evidence), default=0.0)
        retrieval = min(1.0, top / 1.2) * cfg.w_retrieval
        breakdown["retrieval"] = round(retrieval, 4)

        # 2) 图谱关联：命中根因数量，≥2 个满分
        n_causes = len(graph_result.get("root_causes", []))
        graph = min(1.0, n_causes / 2) * cfg.w_graph
        breakdown["graph"] = round(graph, 4)

        # 3) 现场数据一致性：REAL 数据满分；MOCK 数据折半；无数据为 0
        real_count = sum(1 for p in scada_data if p.get("data_status") == "REAL")
        mock_count = sum(1 for p in scada_data if p.get("data_status") == "MOCK")
        good_quality = sum(1 for p in scada_data if p.get("quality") == "GOOD")
        if real_count:
            scada_score = min(1.0, good_quality / max(real_count, 1))
        elif mock_count:
            scada_score = 0.35                      # MOCK 只给保守贡献
        else:
            scada_score = 0.0
        scada_contrib = scada_score * cfg.w_scada
        breakdown["scada"] = round(scada_contrib, 4)

        # 4) 证据完整性：三类证据（检索/图谱/SCADA）齐全度
        sources = sum([
            1 if evidence else 0,
            1 if graph_result else 0,
            1 if scada_data else 0,
        ])
        completeness = (sources / 3) * cfg.w_completeness
        breakdown["completeness"] = round(completeness, 4)

        # 5) 故障码精确匹配加成
        code_bonus = cfg.w_code_bonus if detected_codes else 0.0
        breakdown["code_bonus"] = round(code_bonus, 4)

        # 汇总
        score = retrieval + graph + scada_contrib + completeness + code_bonus

        # 证据冲突降权：不同来源根因集合交集为空则视为冲突
        if self._has_conflict(evidence, graph_result):
            score *= 0.85
            breakdown["conflict_penalty"] = -0.15

        # MOCK 场景封顶
        has_mock = mock_count > 0 and real_count == 0
        if has_mock:
            score = min(cfg.mock_cap, score)
            breakdown["mock_cap"] = cfg.mock_cap

        score = round(max(0.0, min(0.99, score)), 4)

        # 生成可解释依据
        basis = (
            f"检索{retrieval:.2f}+图谱{graph:.2f}+SCADA{scada_contrib:.2f}"
            f"({'MOCK降权' if has_mock else 'REAL' if real_count else '无数据'})"
            f"+完整{completeness:.2f}+码{code_bonus:.2f}"
        )
        need_review = score < cfg.review_threshold

        return {
            "score": score,
            "basis": basis,
            "need_review": need_review,
            "breakdown": breakdown,
        }

    @staticmethod
    def _has_conflict(evidence: list[dict], graph_result: dict) -> bool:
        """检查检索证据与图谱结论是否存在明显冲突（简化判定）。

        参数：
            evidence: 检索证据。
            graph_result: 图谱结果。
        返回：
            True 表示检测到冲突。
        """
        if not evidence or not graph_result:
            return False
        graph_causes = set(str(x) for x in graph_result.get("root_causes", []))
        if not graph_causes:
            return False
        # 若证据正文提到的根因与图谱根因完全无交集，视为潜在冲突
        evidence_text = " ".join(str(e.get("content", "")) for e in evidence)
        return not any(cause in evidence_text for cause in graph_causes if len(cause) >= 3)
