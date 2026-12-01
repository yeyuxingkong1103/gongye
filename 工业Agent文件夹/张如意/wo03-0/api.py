"""工单03-0 API：四子工单端到端综合验收。

平台自动发现 META + router；chat_turn 供统一平台 /api/wo03-0/chat 调用。
sys.path 插入 delivery 根 + wo03-0/src 两路径（避免同名 src 包互相覆盖）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from fastapi import APIRouter  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from acceptance import get_acceptance  # noqa: E402
from pipeline import CASE_QUERY, get_pipeline  # noqa: E402

META = {
    "id": "wo03-0",
    "track": "intelligence",
    "title": "工单03-0 · 四子工单端到端综合验收",
    "work_order": "工单03-0：【智能化实现型工单】母胎智能化路径完整实现与精度_性能调优（4个工单）.pdf",
    "opening": ("港口门机 ERR04 案例 15 动作端到端流水线（故障提报→数据沉淀）+ "
                "18 维综合验收矩阵 + 9 条一票否决逐条证据核验 + 全链路 Trace；"
                "SCADA/ERP/EAM 全 MOCK，禁止以单模块成功代替整链交付"),
    "samples": [
        {"q": CASE_QUERY, "expect": "15 个动作全部完成，每步标注 REAL_KB/MOCK"},
        {"q": "综合验收通过率是多少？哪些项降级？", "expect": "矩阵 15/18=83.33%，3 项环境降级"},
        {"q": "9 条一票否决核验结果如何？", "expect": "9/9 通过，每条附证据与实现位置"},
    ],
    "acceptance": [
        {"item": "15 动作串行链路 + 每步数据分级 + Trace", "method": "GET /api/wo03-0/pipeline"},
        {"item": "综合验收矩阵逐项目标/实测/证据/通过降级", "method": "GET /api/wo03-0/acceptance"},
        {"item": "9 条一票否决逐条核验（证据+实现位置）", "method": "GET /api/wo03-0/veto"},
        {"item": "汇总分析 + 诚实降级清单", "method": "GET /api/wo03-0/analysis"},
    ],
}

router = APIRouter(prefix="/api/wo03-0", tags=["wo03-0"])


class PipelineReq(BaseModel):
    query: str = CASE_QUERY
    session_id: str = "wo03-0-err04-e2e"


@router.get("/meta")
def meta():
    return META


@router.get("/pipeline")
def pipeline_get():
    return get_pipeline()


@router.post("/pipeline")
def pipeline_endpoint(req: PipelineReq):
    return get_pipeline()


@router.get("/acceptance")
def acceptance_endpoint():
    return get_acceptance()


@router.get("/veto")
def veto_endpoint():
    acc = get_acceptance()
    return {"total": acc["veto_summary"]["total"],
            "passed": acc["veto_summary"]["passed"],
            "failed": acc["veto_summary"]["failed"],
            "checks": acc["veto"]}


@router.get("/analysis")
def analysis_endpoint():
    pl, acc = get_pipeline(), get_acceptance()
    return {
        "module": "wo03-0",
        "case": pl["case"],
        "actions": pl["summary"],
        "acceptance": acc["matrix_summary"],
        "veto": acc["veto_summary"],
        "degradations": acc["degradations"],
        "evidence_files": [
            "wo03-0/data/artifacts/wo03-0_pipeline.json",
            "wo03-0/data/artifacts/wo03-0_acceptance.json",
        ],
        "data_status": "MOCK",
    }


def chat_turn(query: str, session_id: str = "default") -> dict:
    """统一平台对话入口：确定性摘要，不调用在线 LLM。"""
    pl, acc = get_pipeline(), get_acceptance()
    sm, am, vm = pl["summary"], acc["matrix_summary"], acc["veto_summary"]
    q = str(query)
    if any(k in q for k in ("否决", "红线", "veto", "V0")):
        answer = (f"9 条一票否决核验：{vm['passed']}/{vm['total']} 通过、{vm['failed']} 不通过；"
                  "每条均附证据与实现位置（诊断证据/历史案例/编造SCADA/安全LOTO/低置信转人工/"
                  "资质/授权/专家审核/可追溯）。")
    elif any(k in q for k in ("通过率", "验收矩阵", "降级", "多少项")):
        answer = (f"综合验收矩阵：{am['passed']}/{am['total']} 通过，"
                  f"通过率 {am['pass_rate']:.2%}；{am['degraded']} 项降级"
                  "（真实外部服务、LLM 真调用、多模态解析），均非单模块替代。")
    elif any(k in q for k in ("15", "动作", "链路", "流水线", "ERR04", "04")):
        answer = (f"港口门机 ERR04 案例 15 动作端到端完成 "
                  f"{sm['completed_actions']}/{sm['total_actions']}：故障提报→黑话转写→知识检索→图谱→"
                  "SCADA校验→证据融合→诊断→安全校验→JSON→ERP备件→缺件判断→派工→审批→工单创建→数据沉淀。"
                  "ERR04 与全部测点/库存均为 MOCK，教学库无对应原文。")
    else:
        answer = ("我是工单03-0 四子工单综合验收助手，可回答：15 动作链路与逐步数据分级、"
                  "18 维验收矩阵通过率、9 条一票否决证据、诚实降级清单。"
                  "所有外部系统为 MOCK，不声称真实上线。")
    return {
        "answer": answer,
        "trace": {"module": "wo03-0", "trace_id": pl["trace"]["trace_id"],
                  "spans": [{"name": s["name"], "status": s["status"],
                             "duration_ms": s["duration_ms"]}
                            for s in pl["trace"]["spans"]],
                  "session_id": session_id},
        "data": {"actions": sm, "acceptance": am, "veto": vm,
                 "degradations": acc["degradations"], "data_status": "MOCK"},
    }
