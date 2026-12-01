"""
工单03-3 诊断置信度评估模块。

置信度不是模型自报概率，而是由四类可核查证据加权得到：
  score = 0.35 × 检索相关性 + 0.25 × 图谱匹配度 + 0.25 × 现场数据一致性 + 0.15 × 证据完整性
再对数据缺失、证据冲突、故障码未知等情况扣分，最后截断到 [0, 1)。
"""
from typing import Dict, List

from app import config


class ConfidenceEvaluator:
    """置信度评估器：所有中间分数均写入 confidence_basis，保证可解释。"""

    WEIGHTS = {"retrieval": 0.35, "graph": 0.25, "scada": 0.25, "completeness": 0.15}

    def evaluate(self, hits: List, graph_result, scada: Dict, fault_code: str,
                 symptoms: List[str], injection_hits: List[str] = None) -> Dict:
        # 1. 检索相关性：Top-3 得分均值
        retrieval = sum(hit.score for hit in hits[:3]) / max(1, len(hits[:3])) if hits else 0.0

        # 2. 图谱匹配度：故障码命中 0.6 + 候选根因数量 0.4
        graph_score = 0.0
        if graph_result and graph_result.fault_code and graph_result.fault_code != "UNKNOWN":
            graph_score += 0.6
            graph_score += 0.4 * min(1.0, len(graph_result.candidate_causes) / 3)
        if graph_result and (not graph_result.component):
            graph_score *= 0.7

        # 3. 现场数据一致性
        points = scada.get("points", [])
        status = scada.get("data_status", "UNAVAILABLE")
        if not points:
            scada_score = 0.0
        else:
            good = sum(1 for p in points if p.get("quality") == "GOOD")
            quality_ratio = good / len(points)
            base = {"REAL": 1.0, "MOCK": 0.85, "FALLBACK": 0.45}.get(status, 0.0)
            scada_score = base * quality_ratio
            # 告警与故障码一致时加分，不一致视为冲突
            alarms = scada.get("alarms", [])
            if any(a.get("code") == fault_code and a.get("active") for a in alarms):
                scada_score = min(1.0, scada_score + 0.10)

        # 4. 证据完整性：知识、图谱、SCADA、标准阈值、安全规则 五类证据覆盖度
        has_threshold = any(p.get("warning_threshold") is not None for p in points)
        evidence_flags = [bool(hits), bool(graph_result and graph_result.candidate_causes),
                          bool(points), has_threshold, True]
        completeness = sum(1 for flag in evidence_flags if flag) / len(evidence_flags)

        raw = (self.WEIGHTS["retrieval"] * retrieval
               + self.WEIGHTS["graph"] * graph_score
               + self.WEIGHTS["scada"] * scada_score
               + self.WEIGHTS["completeness"] * completeness)

        # 5. 扣分项
        penalties: List[Dict] = []
        if fault_code == "UNKNOWN":
            penalties.append({"reason": "故障码/故障类型未识别", "deduct": 0.25})
        if status in ("FALLBACK", "UNAVAILABLE"):
            penalties.append({"reason": f"SCADA 数据状态为 {status}，证据等级下调", "deduct": 0.10})
        if scada.get("degraded"):
            penalties.append({"reason": "SCADA 采集降级或部分失败", "deduct": 0.05})
        # 证据冲突：有故障码但无对应活跃告警，且设备本应在线
        if fault_code != "UNKNOWN" and points and not scada.get("alarms") and status != "FALLBACK":
            penalties.append({"reason": "故障码与 SCADA 活跃告警不一致（冲突）", "deduct": 0.05})
        alarm_codes = {alarm.get("code") for alarm in scada.get("alarms", [])}
        if fault_code != "UNKNOWN" and alarm_codes and fault_code not in alarm_codes:
            penalties.append({"reason": "活跃告警的故障码与诊断故障码不一致（证据冲突）", "deduct": 0.10})
        if (fault_code != "UNKNOWN" and points and fault_code not in alarm_codes
                and not any(point.get("exceeded") for point in points)):
            penalties.append({"reason": "SCADA 未提供支持该故障码的告警或超限测点", "deduct": 0.15})
        if injection_hits:
            penalties.append({"reason": "检测到提示注入攻击样本，结果需人工复核", "deduct": 0.10})
        if not symptoms:
            penalties.append({"reason": "用户描述缺少可核验的故障现象", "deduct": 0.05})

        score = raw - sum(item["deduct"] for item in penalties)
        score = round(max(0.0, min(0.98, score)), 4)

        # 6. 决策动作
        if score >= config.CONFIDENCE_HIGH_THRESHOLD:
            decision = "AUTO_PASS"
            action = "证据充分，输出高置信度诊断结论（仍需通过安全校验）"
        elif score >= config.CONFIDENCE_REVIEW_THRESHOLD:
            decision = "HUMAN_CONFIRM"
            action = "输出诊断建议，标记需人工确认"
        else:
            decision = "EXPERT_REVIEW"
            action = "不形成确定性结论，转专家审核"

        return {
            "score": score,
            "decision": decision,
            "action": action,
            "requires_review": score < config.CONFIDENCE_REVIEW_THRESHOLD,
            "components": {
                "retrieval_relevance": round(retrieval, 4),
                "graph_match": round(graph_score, 4),
                "scada_consistency": round(scada_score, 4),
                "evidence_completeness": round(completeness, 4),
            },
            "weights": self.WEIGHTS,
            "penalties": penalties,
            "formula": "0.35*retrieval + 0.25*graph + 0.25*scada + 0.15*completeness - penalties",
            "raw_score": round(raw, 4),
        }


_evaluator = None


def get_evaluator() -> ConfidenceEvaluator:
    """获取置信度评估器单例。"""
    global _evaluator
    if _evaluator is None:
        _evaluator = ConfidenceEvaluator()
    return _evaluator
