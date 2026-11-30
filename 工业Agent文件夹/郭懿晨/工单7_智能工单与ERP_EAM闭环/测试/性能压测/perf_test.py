"""工单7 性能压测：工单生成+ERP校验+派工推荐 QPS/时延。"""
from __future__ import annotations
import asyncio, itertools, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "工单7_智能工单与ERP_EAM闭环" / "研发" / "src"
SHOT = ROOT / "工单7_智能工单与ERP_EAM闭环" / "测试" / "截图"
for p in (str(ROOT), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                        # noqa: E402
from farmind.perf import sweep                 # noqa: E402
from farmind.models import DiagnosisResult     # noqa: E402
from workorder_service import WorkOrderService  # noqa: E402

LEVELS = [1, 4, 8, 16]
TOTAL = 40


def make_diagnosis() -> DiagnosisResult:
    return DiagnosisResult(
        fault_classification={"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                              "fault_code": "ERR04"},
        confidence_score=0.88,
        evidence_sources=[{"source": "故障库/补充案例_起升变频器ERR04过流.md", "section": "案例51"}],
        repair_steps_with_safety=[{"step_order": 1, "is_safety_warning": True,
                                   "action": "【LOTO】停电→验电→放电→挂接地线→挂牌上锁"}],
        required_spares=[{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT", "quantity": 1}],
        estimated_hours_and_level={"estimated_hours": 2.5, "urgency_level": "P1",
                                   "assignee_skill_required": "高压电工持证"},
    )


def main() -> dict:
    svc = WorkOrderService()
    counter = itertools.count()

    def one():
        key = f"PERF-{next(counter)}"
        asyncio.run(svc.process(make_diagnosis(), idempotency_key=key))

    results = sweep(one, LEVELS, total=TOTAL)
    rows = {c: results[c].to_dict() for c in LEVELS}

    viz.line_chart(LEVELS, {"QPS": [rows[c]["qps"] for c in LEVELS]},
                   "工单7 工单闭环 并发-QPS 曲线", SHOT / "08_QPS并发曲线.png",
                   xlabel="并发数", ylabel="QPS")
    viz.line_chart(LEVELS, {"p50": [rows[c]["p50_ms"] for c in LEVELS],
                            "p95": [rows[c]["p95_ms"] for c in LEVELS]},
                   "工单7 工单闭环 并发-时延曲线", SHOT / "09_并发时延曲线.png",
                   xlabel="并发数", ylabel="ms")
    report = {"levels": rows}
    (Path(__file__).resolve().parent / "perf_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({c: {"qps": rows[c]["qps"], "p95_ms": rows[c]["p95_ms"]} for c in LEVELS},
                     ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
