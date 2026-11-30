"""工单3（03-0）测试执行器：跑 unittest + 生成 15 动作/验收矩阵截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单3_智能化总体集成" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                       # noqa: E402
from integration_pipeline import IntegrationPipeline  # noqa: E402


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
                          "工单3 单元测试结果", SHOT / "01_单元测试通过情况.png")

    report = IntegrationPipeline().run()

    # 15 动作通过情况
    viz.bar_chart([a["name"] for a in report["actions"]],
                  [1 if a["passed"] else 0 for a in report["actions"]],
                  f"工单3 十五动作验收（{report['actions_passed']}/15）",
                  SHOT / "02_十五动作验收.png", ylabel="通过", color="#10AC84", fmt="{:.0f}")

    # 一票否决项
    viz.bar_chart([v["item"] for v in report["veto_checks"]],
                  [1 if v["passed"] else 0 for v in report["veto_checks"]],
                  f"工单3 一票否决核验（{sum(v['passed'] for v in report['veto_checks'])}/9）",
                  SHOT / "03_一票否决.png", ylabel="通过", color="#EE5A24", fmt="{:.0f}")

    # E2E 回放
    d = report["diagnosis"]
    wo = report["workorder"]
    body = (f"输入: {report['query']}\n\n"
            f"诊断: {d['fault_classification']['fault_type']} / {d['fault_classification']['fault_code']}\n"
            f"置信度: {d['confidence_score']} | 安全: {d['safety_passed']}\n"
            f"首步: {d['repair_steps_with_safety'][0]['action'][:40]}...\n"
            f"备件: {[s['part_no'] for s in d['required_spares']]}\n\n"
            f"工单: {wo['workorder_id']} 状态={wo['status']} 技师={wo.get('assignee')}\n"
            f"派工候选: {[c['name'] for c in report['dispatch']['candidates']]}\n"
            f"ERP: local={report['erp'][0]['local_stock']} 跨仓={report['erp'][0]['cross_warehouse']}\n"
            f"调拨草稿: {len(report['transfer_drafts'])} 条\n"
            f"Trace: {report['trace']['trace_id']}\n"
            f"飞轮: {report['flywheel']['status']} {report['flywheel'].get('version')}")
    viz.text_panel("工单3 ERR04 端到端综合案例回放", body, SHOT / "04_E2E回放.png")

    # 验收矩阵
    viz.bar_chart(["动作通过", "否决通过", "安全", "六要素"],
                  [report["actions_passed"] / 15 * 100,
                   sum(v["passed"] for v in report["veto_checks"]) / 9 * 100,
                   100 if d["safety_passed"] else 0,
                   (6 - len([k for k in ["fault_classification", "confidence_score", "evidence_sources",
                                         "repair_steps_with_safety", "required_spares",
                                         "estimated_hours_and_level"] if not d.get(k)])) / 6 * 100],
                  "工单3 综合验收矩阵（%）", SHOT / "05_验收矩阵.png",
                  ylabel="%", color="#5f27cd", fmt="{:.0f}")

    out = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "report": report,
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ["tests_total", "tests_passed", "tests_failed"]},
                     ensure_ascii=False))
    print("15动作:", report["actions_passed"], "/15 | 否决:", report["veto_all_pass"],
          "| 工单:", report["workorder"]["status"])
    return out


if __name__ == "__main__":
    main()
