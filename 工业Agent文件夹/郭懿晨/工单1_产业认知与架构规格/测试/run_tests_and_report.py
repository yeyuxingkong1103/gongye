"""工单01 测试执行器：跑 unittest + 生成数据盘点/黑话/安全校验截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单1_产业认知与架构规格" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                    # noqa: E402
from data_inventory import DataInventory   # noqa: E402
from jargon_map import JargonMapper        # noqa: E402
from safety_rules import SafetyRuleEngine  # noqa: E402


class Recorder(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.records = []

    def addSuccess(self, t):
        super().addSuccess(t)
        self.records.append((t.shortDescription() or t.id().split(".")[-1], True))

    def addFailure(self, t, e):
        super().addFailure(t, e)
        self.records.append((t.shortDescription() or t.id().split(".")[-1], False))

    def addError(self, t, e):
        super().addError(t, e)
        self.records.append((t.shortDescription() or t.id().split(".")[-1], False))


def main() -> dict:
    suite = unittest.TestLoader().discover(str(TEST_DIR), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2, resultclass=Recorder).run(suite)

    viz.test_report_image([n for n, _ in result.records], [ok for _, ok in result.records],
                          "工单01 单元测试结果", SHOT / "01_单元测试通过情况.png")

    inv = DataInventory()
    counts = inv.counts_for_chart()
    viz.bar_chart(list(counts.keys()), list(counts.values()),
                  "工单01 知识库数据资产分布（按业务分类）",
                  SHOT / "02_数据资产分布.png", ylabel="文件数", color="#10AC84")

    m = JargonMapper()
    lines = ["黑话 -> 规范术语 -> 代码"]
    for jargon, info in list(m.mapping.items())[:10]:
        lines.append(f"「{jargon}」 -> {info['term']} -> {info['code']}")
    viz.text_panel("工单01 车间黑话映射字典", "\n".join(lines),
                   SHOT / "03_黑话映射字典.png")

    engine = SafetyRuleEngine()
    cases = {
        "合法步骤": [{"step_order": 1, "is_safety_warning": True,
                      "action": "【LOTO】停电→验电→放电→挂接地线→挂牌上锁，母线电压<36V 开盖"}],
        "违规步骤": [{"step_order": 1, "action": "打开柜门带电拆卸变频器输出铜排"}],
    }
    body = ""
    checks = {}
    for name, steps in cases.items():
        res = engine.check_steps(steps)
        checks[name] = res
        body += f"[{name}] passed={res['passed']} issues={res['issues']}\n"
    viz.text_panel("工单01 LOTO 安全红线校验演示", body, SHOT / "04_LOTO安全校验.png")

    summary = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "inventory": {k: inv.summary()[k] for k in ["category_count", "file_count", "total_kb"]},
        "safety_rules": len(engine.rules),
        "safety_checks": checks,
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    main()
