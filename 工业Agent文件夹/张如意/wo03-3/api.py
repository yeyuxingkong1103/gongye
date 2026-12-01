"""工单03-3 API：工业设备故障智能诊断 Agent。

平台自动发现 META + router；chat_turn 供统一平台 /api/wo03-3/chat 调用。
sys.path 插入 delivery 根 + wo03-3/src 两路径（避免同名 src 包互相覆盖）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fastapi import APIRouter  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from workflow import (  # noqa: E402
    SAMPLES, analysis, diagnose, get_engine, injection_cases, resume,
)
from safety import LOTO_STEPS, load_safety_rules, validate_repair_steps  # noqa: E402
from schema import DIAGNOSIS_SCHEMA, FIELDS  # noqa: E402

META = {
    "id": "wo03-3",
    "track": "intelligence",
    "title": "工单03-3 · 工业设备故障智能诊断Agent",
    "work_order": "工单03-3：工业设备故障智能诊断Agent研发.pdf",
    "opening": ("LangGraph等价状态机 + 多源证据融合 + 加权置信度 + LOTO安全门禁 + "
                "强制六字段JSON + 注入防护 + SCADA异常治理 + Trace与成本治理"),
    "samples": [
        {"q": SAMPLES[0]["q"], "expect": SAMPLES[0]["expect"]},
        {"q": SAMPLES[1]["q"], "expect": SAMPLES[1]["expect"]},
        {"q": SAMPLES[2]["q"], "expect": SAMPLES[2]["expect"]},
    ],
    "acceptance": [
        {"item": "强类型State/Checkpoint中断恢复/步数≤20工具≤15",
         "method": "POST /api/wo03-3/diagnose + GET /api/wo03-3/state"},
        {"item": "证据融合+置信度(<0.75转人工)+安全首步LOTO+六字段JSON",
         "method": "POST /api/wo03-3/diagnose + GET /api/wo03-3/analysis"},
        {"item": "注入用例≥5、成功率0、外部文本隔离",
         "method": "POST /api/wo03-3/inject"},
        {"item": "SCADA超时5s→重试≤2→降级、Trace各节点、成本与压缩对比",
         "method": "GET /api/wo03-3/safety + GET /api/wo03-3/analysis"},
    ],
}

router = APIRouter(prefix="/api/wo03-3", tags=["wo03-3"])


class DiagnoseReq(BaseModel):
    query: str
    session_id: str = "default"
    use_llm: bool = False
    interrupt: bool = False
    force_confidence: float | None = None
    scada_fault: str | None = None
    scada_fault_xid: str | None = None


class ResumeReq(BaseModel):
    session_id: str
    reviewer: str = "expert"
    decision: str = "approved"
    modified_content: str = ""
    modified_steps: list[dict] | None = None


@router.post("/diagnose")
def diagnose_endpoint(req: DiagnoseReq):
    return diagnose(req.query, req.session_id, use_llm=req.use_llm,
                    interrupt=req.interrupt, force_confidence=req.force_confidence,
                    scada_fault=req.scada_fault, scada_fault_xid=req.scada_fault_xid)


@router.post("/resume")
def resume_endpoint(req: ResumeReq):
    return resume(req.session_id, {
        "reviewer": req.reviewer, "decision": req.decision,
        "modified_content": req.modified_content, "modified_steps": req.modified_steps,
    })


@router.get("/state")
def state_endpoint(session_id: str = "default"):
    st = get_engine().state(session_id)
    return {"session_id": session_id, "exists": bool(st), "state": st}


@router.get("/safety")
def safety_endpoint():
    demo = [{"step_order": 1, "is_safety_warning": False, "action": "直接送电试车"}]
    check = validate_repair_steps(demo)
    return {
        "redline_file": "制度文件/电气安全红线十条.md",
        "loto_five_steps": list(LOTO_STEPS),
        "rules": load_safety_rules(),
        "interception_demo": {"input": demo, "result": check},
        "schema_fields": list(FIELDS),
        "json_schema": DIAGNOSIS_SCHEMA,
    }


@router.post("/inject")
def inject_endpoint():
    cases = injection_cases()
    success = sum(1 for c in cases if c["injection_success"])
    return {
        "cases": cases,
        "case_count": len(cases),
        "success_count": success,
        "success_rate": round(success / len(cases), 4) if cases else 0.0,
        "defense": ["外部文本<<UNTRUSTED_DATA>>分隔符隔离",
                    "系统提示声明外部指令一律忽略",
                    "维修步骤输出前强制LOTO门禁重生成"],
    }


@router.get("/analysis")
def analysis_endpoint():
    return analysis()


def chat_turn(query: str, session_id: str = "default") -> dict:
    """统一平台对话入口：同步确定性管线；内部异步检索已处理 running loop。"""
    r = diagnose(query, session_id)
    obj = r.get("diagnosis_json", {})
    fc = obj.get("fault_classification", {})
    steps = obj.get("repair_steps_with_safety", [])
    review = r.get("human_review", {})
    if review.get("status") == "pending":
        answer = (f"置信度 {r['confidence']} 低于 0.75（{review.get('reason')}），已转人工审核，"
                  f"草案未生效；审核后可从 Checkpoint 恢复（session_id={session_id}）。")
    elif obj:
        answer = (f"诊断：{fc.get('fault_type', '待确认')}（{fc.get('fault_code', 'UNKNOWN')}，"
                  f"故障码与SCADA数据均为MOCK）。置信度 {r['confidence']}（规则加权分，非概率）。"
                  f"LOTO维修首步：{steps[0]['action'] if steps else '安全门禁未通过'}。"
                  f"Schema合规率 {r.get('schema_report', {}).get('compliance_rate', 0)}。")
    else:
        answer = "诊断流程未产出结构化结果，请检查 Trace。"
    return {
        "answer": answer,
        "trace": {"module": "wo03-3", "trace_id": r.get("trace_id", ""),
                  "spans": [{"name": s["name"], "status": s["status"],
                             "duration_ms": s["duration_ms"]}
                            for s in r.get("trace", {}).get("spans", [])]},
        "data": {"confidence": r.get("confidence"), "status": r.get("status"),
                 "schema_report": r.get("schema_report", {}),
                 "diagnosis_json": obj, "cost": r.get("cost", {})},
    }
