"""工单8（04）测试执行器：跑 unittest + 生成选型/量化/路由/网关截图。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent / "自动化测试"
SHOT = Path(__file__).resolve().parent / "截图"
SHOT.mkdir(parents=True, exist_ok=True)
for p in (str(ROOT), str(ROOT / "工单8_私有化部署与推理加速" / "研发" / "src"), str(TEST_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from farmind import viz                          # noqa: E402
from model_router import ModelRouter, QUANT_SCHEMES  # noqa: E402
from gateway import GatewayService               # noqa: E402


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
                          "工单8 单元测试结果", SHOT / "01_单元测试通过情况.png")

    r = ModelRouter()
    # 选型矩阵
    rows = r.rank_models()
    viz.bar_chart([x["model"] for x in rows], [x["score"] for x in rows],
                  "工单8 模型选型对比矩阵（综合评分）", SHOT / "02_模型选型.png",
                  ylabel="综合评分", color="#2E86DE")

    # 量化显存/速度
    quants = list(QUANT_SCHEMES.keys())
    viz.multi_bar(quants,
                  {"72B显存(GB)": [r.vram_gb(72, q) for q in quants],
                   "相对速度": [QUANT_SCHEMES[q]["speed"] for q in quants]},
                  "工单8 FP16/FP8/INT4 量化对比（估算）", SHOT / "03_量化对比.png")

    # 路由分布
    queries = [("轴承温度高", 0.2), ("接触器打火", 0.3), ("电机过热排查", 0.5),
               ("变频器ERR04复杂诊断", 0.9), ("全厂失电应急推演", 0.95), ("点检标准查询", 0.1)]
    dec = [r.route(q, c) for q, c in queries]
    edge = sum(1 for d in dec if d.tier == "edge")
    viz.bar_chart(["边缘(7B/14B)", "中心(72B)"], [edge, len(dec) - edge],
                  "工单8 中心-边缘任务分配（6 条样例）", SHOT / "04_路由分布.png",
                  ylabel="请求数", color="#10AC84", fmt="{:.0f}")

    # 成本报表
    for q, c in queries:
        r.route(q, c)
    rep = r.cost_report()
    models = list(rep["by_model"].keys())
    viz.bar_chart(models, [rep["by_model"][m]["cost_yuan"] for m in models],
                  "工单8 分模型 Token 成本（元）", SHOT / "05_成本报表.png",
                  ylabel="元", color="#F79F1F", fmt="{:.4f}")

    # 网关 OpenAI 兼容响应
    res = GatewayService().handle_chat("主起升汇川变频器跳红灯报04怎么办", 0.9)
    viz.text_panel("工单8 网关 /v1/chat/completions 响应", json.dumps(res, ensure_ascii=False, indent=2)[:1800],
                   SHOT / "06_网关响应.png")

    out = {
        "tests_total": len(result.records),
        "tests_passed": sum(ok for _, ok in result.records),
        "tests_failed": sum(not ok for _, ok in result.records),
        "test_cases": [{"name": n, "passed": ok} for n, ok in result.records],
        "model_ranking": rows,
        "quant": {q: {"vram_72b_gb": r.vram_gb(72, q), **QUANT_SCHEMES[q]} for q in quants},
        "routing": [d.to_dict() for d in dec],
        "cost": rep,
    }
    (Path(__file__).resolve().parent / "test_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ["tests_total", "tests_passed", "tests_failed"]},
                     ensure_ascii=False))
    return out


if __name__ == "__main__":
    main()
