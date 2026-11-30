"""工单7（03-4）测试执行器：跑 unittest + 生成工单/派工/MCP/飞轮截图。"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单7_智能工单与ERP_EAM闭环" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                                     # noqa: E402
from farmind.models import DiagnosisResult, WorkOrder, WorkOrderStatus  # noqa: E402
from workorder_service import WorkOrderService              # noqa: E402
from eam_tool import EAMTool                                # noqa: E402
from mcp_registry import build_default_registry             # noqa: E402
from knowledge_flywheel import KnowledgeFlywheel            # noqa: E402

LOTO = {"step_order": 1, "is_safety_warning": True,
        "warning_source": "电气安全红线十条.md 第3条",
        "action": "【LOTO】停电→验电→放电→挂接地线→挂牌上锁"}


def make_diagnosis() -> DiagnosisResult:
    return DiagnosisResult(
        fault_classification={"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                              "fault_code": "ERR04", "root_cause": [{"candidate": "IGBT异常", "status": "待检测确认"}]},
        confidence_score=0.88,
        evidence_sources=[{"source": "故障库/补充案例_起升变频器ERR04过流.md", "section": "案例51"}],
        repair_steps_with_safety=[LOTO, {"step_order": 2, "action": "摇表测绝缘"}],
        required_spares=[{"part_no": "SP-INV-IGBT-03", "part_name": "IGBT", "quantity": 1}],
        estimated_hours_and_level={"estimated_hours": 2.5, "urgency_level": "P1",
                                   "assignee_skill_required": "高压电工持证"},
    )


class Recorder(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.records = []

    def addSuccess(self, t):
        super().addSuccess(t); self.records.append((t.shortDescription() or t.id().split(".")[-1], True))

    def addFailure(self, t, e):
        super().addFailure(t, e); self.records.append((t.shortDescription() or t.id().split(".")[-1], False))

    def addError(self, t, e):
        super().addError(t, e); self.records.append((t.shortDescription() or t.id().split(".")[-1], False))


def main() -> dict:
    suite = unittest.TestLoader().discover(str(TEST_DIR), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2, resultclass=Recorder).run(suite)
    viz.test_report_image([n for n, _ in result.records], [ok for _, ok in result.records],
                          "工单7 单元测试结果", SHOT / "01_单元测试通过情况.png")

    svc = WorkOrderService()
    r = asyncio.run(svc.process(make_diagnosis(), idempotency_key="RPT-001"))
    wo = r["workorder"]

    viz.text_panel("工单7 标准工单 JSON（六要素承接）", json.dumps(wo, ensure_ascii=False, indent=2)[:1800],
                   SHOT / "02_工单JSON.png")

    # ERP 库存
    erp = r["erp_results"][0]
    viz.bar_chart(["本地库存", "安全库存", "跨仓库存"],
                  [erp["local_stock"] or 0, erp["safety_stock"] or 0,
                   sum(x["stock"] for x in erp["cross_warehouse"])],
                  "工单7 ERP 备件库存（IGBT）", SHOT / "03_ERP库存.png",
                  ylabel="数量", color="#EE5A24", fmt="{:.0f}")

    # 派工推荐
    cands = r["dispatch"]["candidates"]
    if cands:
        viz.bar_chart([c["name"] for c in cands], [c["match_score"] for c in cands],
                      "工单7 智能派工推荐（资质过滤后）", SHOT / "04_派工推荐.png",
                      ylabel="匹配分", color="#2E86DE")

    # 状态机
    wid = wo["workorder_id"]
    svc.approve(wid)
    body = f"工单 {wid} 状态流转：\n\n" + "\n".join(
        f"{s['from']} → {s['to']} | {s['operator']} | {s['note']}"
        for s in svc._orders[wid].state_log)
    viz.text_panel("工单7 状态机流转记录", body, SHOT / "05_状态机.png")

    # MCP 工具
    tools = build_default_registry(svc.erp).list_tools()
    tbody = "MCP 动态发现工具：\n\n" + "\n".join(
        f"- {t['name']} | requiresApproval={t['requiresApproval']}\n  {t['description']}" for t in tools)
    viz.text_panel("工单7 MCP 工具清单（三要素）", tbody, SHOT / "06_MCP工具.png")

    # 数据飞轮
    fw = KnowledgeFlywheel()
    wo_obj = WorkOrder(wid, "EQ-PORT-CRANE-03", "East_China", "主起升变频器过流故障",
                       fault_code="ERR04", status=WorkOrderStatus.CLOSED.value)
    fb = {"actual_fault": {"confirmed_root_cause": "IGBT模块热击穿"},
          "repair_record": {"actual_steps": ["LOTO", "更换IGBT"], "actual_spares": ["SP-INV-IGBT-03"],
                            "actual_hours": 3.0}}
    pub = fw.publish(wo_obj, fb)
    fbody = (f"发布状态: {pub['status']}\n版本: {pub.get('version')}\n提交: {pub.get('commit')}\n"
             f"快照: {pub.get('snapshot')}\n回归: {pub.get('regression')}\n\n案例:\n"
             + json.dumps(pub.get("case", {}), ensure_ascii=False, indent=2))
    viz.text_panel("工单7 维修知识数据飞轮", fbody, SHOT / "07_知识飞轮.png")

    out = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "workorder": wo, "erp": erp, "dispatch": r["dispatch"],
        "shortage_alert": r["shortage_alert"], "dispatch_blocked": r["dispatch_blocked"],
        "state_log": svc._orders[wid].state_log, "mcp_tools": tools,
        "flywheel": {k: pub.get(k) for k in ["status", "version", "commit", "regression"]},
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ["tests_total", "tests_passed", "tests_failed"]},
                     ensure_ascii=False))
    print("工单状态:", svc.get(wid)["status"], "备件:", r["shortage_alert"], "阻断:", r["dispatch_blocked"])
    return out


if __name__ == "__main__":
    main()
