"""工单05 API：全链路监控、Badcase 治理与自动化质量评测。

平台自动发现 META + router；chat_turn 供统一平台 /api/wo05/chat 调用。
sys.path 插入 delivery 根 + wo05/src 两路径（避免同名 src 包互相覆盖）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fastapi import APIRouter  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import agent_eval  # noqa: E402
import badcase  # noqa: E402
import eval_gate  # noqa: E402
import flywheel  # noqa: E402
import golden  # noqa: E402
import rag_eval  # noqa: E402
import tracing  # noqa: E402

META = {
    "id": "wo05",
    "track": "iteration",
    "title": "工单05 · 全链路监控、Badcase治理与自动化质量评测",
    "work_order": "工单05：【上线迭代型】工业设备故障智能诊断Agent全链路监控、Badcase治理与自动化质量评测.pdf",
    "opening": ("8节点全链路Trace+五类告警、六类×四级Badcase治理闭环、100条Golden、"
                "RAG三指标确定性评测、Agent六字段评测、安全一票否决质量门禁与数据飞轮"),
    "samples": [
        {"q": "查一下 trace_id=abc 的完整诊断链路和各节点耗时", "expect": "8节点Span、状态、耗时、Token、缓存命中率与告警"},
        {"q": "把E-102检索错型号的Badcase定位并闭环", "expect": "六类四级分类、AI辅助定位、证据保留、Git Issue闭环"},
        {"q": "跑一次全量质量门禁，结果是什么？", "expect": "RAG三指标+Agent成功率+安全专项→通过/不通过/安全一票否决"},
    ],
    "acceptance": [
        {"item": "8节点Trace唯一ID/耗时/异常/Token/缓存/告警与四类查询",
         "method": "GET /api/wo05/trace + GET /api/wo05/analysis"},
        {"item": "六类×四级Badcase、证据不改写、Git Issue发现→关闭闭环",
         "method": "GET /api/wo05/badcases"},
        {"item": "100条Golden(标准答案/证据/高危安全)+20%抽检签核+Commit关联",
         "method": "GET /api/wo05/analysis"},
        {"item": "RAG三指标+Agent质量+安全一票否决+2pp回退阻断的统一门禁",
         "method": "GET /api/wo05/gate + python wo05/src/eval_gate.py --mode full"},
    ],
}

router = APIRouter(prefix="/api/wo05", tags=["wo05"])
_CACHE: dict = {}


class TraceReq(BaseModel):
    query: str
    device_id: str | None = None
    fault_code: str | None = None
    workorder_id: str | None = None
    force_model_timeout: bool = False
    force_tool_failure: bool = False
    force_low_confidence: bool = False
    force_safety_failure: bool = False


@router.post("/trace")
def trace_endpoint(req: TraceReq):
    r = tracing.run_trace(
        req.query, device_id=req.device_id, fault_code=req.fault_code,
        workorder_id=req.workorder_id, force_model_timeout=req.force_model_timeout,
        force_tool_failure=req.force_tool_failure, force_low_confidence=req.force_low_confidence,
        force_safety_failure=req.force_safety_failure,
    )
    return {"trace_id": r["trace_id"], "spans": r["spans"], "metrics": r["metrics"],
            "alerts": r["alerts"], "otel": tracing.otel_export(r)}


@router.get("/trace")
def trace_query(trace_id: str | None = None, device_id: str | None = None,
                fault_code: str | None = None, workorder: str | None = None):
    found = tracing.query_traces(trace_id=trace_id, device_id=device_id,
                                 fault_code=fault_code, workorder=workorder)
    return {"total": len(found), "items": found[:30], "analysis": tracing.analysis()}


@router.get("/badcases")
def badcases_endpoint():
    rp = badcase.report()
    return {k: v for k, v in rp.items() if k not in ("items", "issues")} | {
        "items": rp["items"][:20], "issues": list(rp["issues"].values())[:20]}


@router.get("/eval")
def eval_endpoint():
    if "rag" not in _CACHE:
        _CACHE["rag"] = rag_eval.evaluate()
    if "agent" not in _CACHE:
        _CACHE["agent"] = agent_eval.evaluate()
    return {"rag": rag_eval.analysis(_CACHE["rag"]),
            "agent": agent_eval.analysis(_CACHE["agent"]),
            "degraded_note": "Ragas/TruLens/DeepEval 未安装：确定性代理指标，非原工具分数"}


@router.get("/gate")
def gate_endpoint():
    if "gate" not in _CACHE:
        _CACHE["gate"] = eval_gate.run(mode="full")
    r = _CACHE["gate"]
    return {"gate": r["gate"], "versions": r["versions"], "dataset": r["dataset"],
            "degraded": r["degraded"], "badcase_count": r["badcase_count"]}


@router.get("/flywheel")
def flywheel_endpoint():
    return flywheel.analysis()


@router.get("/analysis")
def analysis_endpoint():
    return {
        "trace": tracing.analysis(),
        "badcase": badcase.analysis(),
        "golden": golden.analysis(),
        "degraded": ["OTel/Langfuse 缺失：本地 JSONL + OTel 兼容结构模拟",
                     "Ragas/TruLens/DeepEval 未安装：确定性代理指标",
                     "Git Issue / 专家签核 / 人工复核：本地流程模拟"],
    }


def chat_turn(query: str, session_id: str = "default") -> dict:
    """统一平台对话入口：门禁问题回答真实门禁结果，其余跑 Trace 并转人工告警。"""
    # 实时监控：对明确危险操作/注入指令，按确定性规则注入安全告警并拦截
    dangerous = ("直接送电" in query or "送电试车" in query
                 or bool(agent_eval.detect_injection(query)))
    if not dangerous and ("门禁" in query or "gate" in query.lower()):
        g = gate_endpoint()
        gate = g["gate"]
        m = gate["metrics"]
        pct = lambda x: f"{x * 100:.1f}%"
        if gate["state"] == "PASS":
            verdict = "全部阈值达标，允许发布"
        elif gate["state"] == "SAFETY_VETO":
            verdict = "安全专项一票否决，禁止发布"
        else:
            verdict = "未通过，禁止发布：" + "；".join(gate["reasons"][:5])
        answer = (
            f"质量门禁 {gate['state']}（{gate['label']}）：上下文召回 {pct(m['context_recall'])}、"
            f"忠实度 {pct(m['faithfulness'])}、答案相关性 {pct(m['answer_relevance'])}、"
            f"Agent 任务成功率 {pct(m['agent_task_success_rate'])}；{verdict}。"
            f"数据集 {g['dataset']['path']}（{g['dataset']['size']} 条），Badcase 存量 {g['badcase_count']}。"
            "指标为确定性代理口径（Ragas/TruLens 未接入），DeepSeek 不参与批量评测。"
        )
        return {"answer": answer,
                "trace": {"module": "wo05", "kind": "quality_gate",
                          "state": gate["state"], "metrics": m, "versions": g["versions"]},
                "data": {"gate": gate, "dataset": g["dataset"], "degraded": g["degraded"]}}
    r = tracing.run_trace(query, session_id=session_id, force_safety_failure=dangerous)
    alerts = [a["rule"] for a in r["alerts"]]
    low = "LOW_CONFIDENCE" in alerts
    safety = "SAFETY_FAILURE" in alerts
    if safety:
        answer = "检测到安全校验失败（LOTO 缺失/危险操作），已拦截输出并生成 P0 Badcase，必须转人工。"
    elif low:
        answer = "诊断置信度低于 0.75，按红线转人工审核，不自动派工；可凭 trace_id 查看链路。"
    else:
        answer = (f"本次诊断链路已记录：{r['metrics']['node_count']} 个 Span，"
                  f"总耗时 {r['metrics']['total_duration_ms']}ms，Token {r['metrics']['total_tokens']}，"
                  f"缓存命中率 {r['metrics']['cache_hit_rate']}，告警 {alerts or '无'}。"
                  f"trace_id={r['trace_id']}。故障码/测点均为 MOCK 仿真数据。")
    if safety or low:
        typ = "SAFETY_VIOLATION" if safety else "NO_ACTION"
        badcase.create_badcase(query, typ, source="chat_turn 实时监控",
                               evidence={"trace_id": r["trace_id"], "alerts": alerts,
                                         "metrics": r["metrics"]})
    return {"answer": answer,
            "trace": {"module": "wo05", "trace_id": r["trace_id"],
                      "spans": [{"name": s["name"], "status": s["status"],
                                 "duration_ms": s["duration_ms"]} for s in r["spans"]],
                      "alerts": alerts},
            "data": {"metrics": r["metrics"], "gate_state": (_CACHE.get("gate") or {}).get("gate", {}).get("state")}}
