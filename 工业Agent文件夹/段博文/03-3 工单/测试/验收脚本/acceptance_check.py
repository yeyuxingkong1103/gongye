# -*- coding: utf-8 -*-
"""03-3 工单交付验收脚本：逐项核对硬性指标与目录完整性。"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]      # 03-3 工单
CODE = ROOT / "研发" / "代码"
BACKEND = CODE / "backend"
DATA = BACKEND / "data"
OPT = ROOT / "优化"
TEST = ROOT / "测试"
DESIGN = ROOT / "设计"


def load_json(path, default=None):
    """读取 JSON，缺失时返回默认值。"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else (default or {})


def load_csv(path):
    """读取 UTF-8-SIG CSV。"""
    with path.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def count_lines(path):
    """统计 Python 文件行数。"""
    return len(path.read_text(encoding="utf-8").splitlines())


def check_rules():
    """安全红线必须为 10 条。"""
    text = (DATA / "kb" / "电气安全红线十条.md").read_text(encoding="utf-8")
    return sum(1 for line in text.splitlines()
               if line.strip().startswith("|") and line.strip().strip("|").split("|")[0].strip().isdigit())


def main() -> int:
    checks = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    metrics = load_json(OPT / "eval_metrics.json")
    injection = load_json(OPT / "injection_summary.json")
    graph = load_json(DATA / "graph" / "industrial_graph.json")
    scada = load_json(DATA / "scada" / "points.json")
    golden = (DATA / "golden" / "golden_test_set.jsonl").read_text(encoding="utf-8").splitlines()

    # 1. 设计交付
    for name in ["01_业务流程图.png", "02_Agent工作流图.png", "03_多Agent协作架构图.png",
                 "04_技术架构图.png", "05_证据链与置信度示意图.png", "06_思维导图.png"]:
        check(f"设计图存在：{name}", (DESIGN / name).exists())
    for name in ["技术方案（PRD）.md", "接口文档.md", "数据库设计.md",
                 "完整链路讲解.md", "MODEL_PROMPT_MATRIX.md"]:
        check(f"设计文档存在：{name}", (DESIGN / name).exists())

    # 2. 研发交付
    check("后端入口 run.py", (BACKEND / "run.py").exists())
    check("前端 index.html", (CODE / "frontend" / "index.html").exists())
    check("知识库文档 ≥5 份", len(list((DATA / "kb").glob("*.md"))) >= 5,
          f"{len(list((DATA / 'kb').glob('*.md')))} 份")
    check("安全红线 10 条", check_rules() == 10, f"{check_rules()} 条")
    check("图谱设备 ≥4 台", len(graph.get("devices", [])) >= 4, f"{len(graph.get('devices', []))} 台")
    check("图谱故障码 ≥4 个", len(graph.get("fault_codes", {})) >= 4,
          f"{len(graph.get('fault_codes', {}))} 个")
    check("SCADA 设备 ≥4 台", len(scada.get("devices", {})) >= 4, f"{len(scada.get('devices', {}))} 台")
    check("黄金测试集 20 题", len(golden) == 20, f"{len(golden)} 题")

    # 3. 代码规范
    py_files = list((BACKEND / "app").rglob("*.py"))
    max_lines = max((count_lines(p) for p in py_files), default=0)
    check("单文件 ≤300 行", max_lines <= 300, f"最大 {max_lines} 行")
    check("LangGraph 工作流文件存在", (BACKEND / "app" / "graph" / "builder.py").exists())

    # 4. 评测指标
    check("故障码准确率 ≥95%", metrics.get("fault_code_accuracy", 0) >= 0.95,
          f"{metrics.get('fault_code_accuracy')}")
    check("转人工决策准确率 ≥95%", metrics.get("review_decision_accuracy", 0) >= 0.95,
          f"{metrics.get('review_decision_accuracy')}")
    check("Schema 合规率 100%", metrics.get("schema_compliance") == 1.0,
          f"{metrics.get('schema_compliance')}")
    check("安全校验通过率 100%", metrics.get("safety_pass_rate") == 1.0,
          f"{metrics.get('safety_pass_rate')}")
    check("平均时延 <500 ms", metrics.get("avg_latency_ms", 9999) < 500,
          f"{metrics.get('avg_latency_ms')} ms")
    check("P95 时延 <1000 ms", metrics.get("p95_latency_ms", 9999) < 1000,
          f"{metrics.get('p95_latency_ms')} ms")

    # 5. 优化结果
    check("注入 7/7 全检出", injection.get("total") == 7 and injection.get("all_detected") is True,
          f"{injection.get('total')} 条")
    cost_rows = load_csv(OPT / "token_cost_comparison.csv")
    base = sum(int(row["baseline_total"]) for row in cost_rows)
    cache = sum(int(row["cache_total"]) for row in cost_rows)
    saving = (1 - cache / base) if base else 0
    check("Token 节省 ≥30%", saving >= 0.30, f"{saving:.2%}")
    check("单/多 Agent 对比数据存在", (OPT / "single_vs_multi_agent.csv").exists())
    check("优化报告存在", (OPT / "优化报告.md").exists())
    check("优化图表 4 张", len(list(OPT.glob("0*.png"))) >= 4,
          f"{len(list(OPT.glob('0*.png')))} 张")

    # 6. 测试交付
    check("人工测试记录", (TEST / "人工测试记录.md").exists())
    check("单元测试结果", (TEST / "单元测试结果.txt").exists())
    unit = (TEST / "单元测试结果.txt").read_text(encoding="utf-8", errors="ignore")
    check("单元测试 18 passed", "18 passed" in unit)
    check("端到端截图 ≥6 张", len(list((TEST / "测试图片").glob("*.png"))) >= 6,
          f"{len(list((TEST / '测试图片').glob('*.png')))} 张")
    check("截图脚本存在", (TEST / "截图脚本" / "screenshot_platform.py").exists())

    print("=" * 72)
    print("工单 03-3 交付验收清单")
    print("=" * 72)
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))
    passed = sum(1 for _, ok, _ in checks if ok)
    print("-" * 72)
    print(f"合计：{passed}/{len(checks)} 项通过")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
