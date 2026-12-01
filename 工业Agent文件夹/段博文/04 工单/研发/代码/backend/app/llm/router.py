"""
中心-边缘模型路由与成本计量。

路由策略（对应任务1第10条）：
- 复杂故障：含故障短代码、多类证据、描述较长 → 中心 Qwen-72B（准确率优先）；
- 简单问答：短问题、常识/点检类 → 边缘 Qwen-7B（时延与成本优先）；
- 边缘服务不可用时自动回退中心，保证可用性。
每次请求按中心/边缘分别记录 Token 与成本，并记录“路由到边缘节省的成本”。
"""
from dataclasses import dataclass
from typing import Dict, List

from app import config, database


@dataclass
class RouteDecision:
    """路由结果：目标模型、位置、原因与价格口径。"""
    route: str          # center | edge
    model: str
    reason: str
    price_in: float
    price_out: float


class ModelRouter:
    """模型路由器。"""

    def decide(self, question: str, codes: List[str], evidence_count: int) -> RouteDecision:
        """按复杂度打分选择中心或边缘模型。"""
        complex_score = 0
        if codes:
            complex_score += 2
        if len(question) > config.EDGE_MAX_CHARS:
            complex_score += 1
        if evidence_count > config.EDGE_MAX_EVIDENCE:
            complex_score += 1
        if any(k in question for k in ("分析原因", "维修步骤", "备件", "工单", "安全")):
            complex_score += 1
        if complex_score >= 2:
            return RouteDecision("center", config.CENTER_MODEL,
                                 f"复杂度{complex_score}：短代码/多证据/需完整维修方案，走中心72B",
                                 config.PRICE["center_input"], config.PRICE["center_output"])
        return RouteDecision("edge", config.EDGE_MODEL,
                             f"复杂度{complex_score}：短问题与常识问答，走边缘7B以降低时延与成本",
                             config.PRICE["edge_input"], config.PRICE["edge_output"])

    @staticmethod
    def cost(decision: RouteDecision, tokens_in: int, tokens_out: int) -> float:
        """按千 Token 计价。"""
        return round(tokens_in / 1000 * decision.price_in + tokens_out / 1000 * decision.price_out, 6)

    @staticmethod
    def edge_saving(tokens_in: int, tokens_out: int) -> float:
        """边缘相对中心的成本节省（用于成本意识与验收报告）。"""
        center = tokens_in / 1000 * config.PRICE["center_input"] + tokens_out / 1000 * config.PRICE["center_output"]
        edge = tokens_in / 1000 * config.PRICE["edge_input"] + tokens_out / 1000 * config.PRICE["edge_output"]
        return round(max(center - edge, 0.0), 6)

    @staticmethod
    def record(trace_id: str, decision: RouteDecision, tokens_in: int, tokens_out: int,
               cost: float, cached: bool = False) -> None:
        """写入成本明细表（按模型分别计量）；计量失败不影响主流程。"""
        from datetime import datetime
        if not config.PERSIST_COST:
            return
        try:
            database.execute(
                """INSERT INTO cost_records(trace_id,model,route,tokens_in,tokens_out,cost,cached,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (trace_id, decision.model, decision.route, tokens_in, tokens_out,
                 cost, 1 if cached else 0, datetime.now().isoformat(timespec="seconds")),
            )
        except Exception:
            # 成本计量是旁路能力，任何写库异常都不能导致诊断失败
            pass

    @staticmethod
    def summary() -> Dict:
        """成本汇总：按路由/模型分组，供监控面板。"""
        rows = database.query(
            """SELECT route, model, COUNT(1) AS calls, SUM(tokens_in) AS tin,
                      SUM(tokens_out) AS tout, SUM(cost) AS cost,
                      SUM(cached) AS cached_calls
               FROM cost_records GROUP BY route, model ORDER BY cost DESC"""
        )
        total = database.query_one("SELECT COALESCE(SUM(cost),0) AS c, COUNT(1) AS n FROM cost_records")
        return {"by_route": rows,
                "total_cost": round(float(total["c"]), 6) if total else 0.0,
                "total_calls": int(total["n"]) if total else 0}
