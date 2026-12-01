# -*- coding: utf-8 -*-
"""03-4 工单交付验收脚本：逐项核对硬性指标与目录完整性。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]      # 03-4 工单
CODE = ROOT / "研发" / "代码"
BACKEND = CODE / "backend"
DATA = BACKEND / "data"
OPT = ROOT / "优化"
TEST = ROOT / "测试"
DESIGN = ROOT / "设计"

sys.path.insert(0, str(BACKEND))


def load_json(path, default=None):
    """读取 JSON，缺失时返回默认值。"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else (default or {})


def count_lines(path):
    """统计 Python 文件行数。"""
    return len(path.read_text(encoding="utf-8").splitlines())


def main() -> int:
    checks = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    tools = load_json(OPT / "tool_selection_summary.json")
    erp = load_json(OPT / "erp_latency_summary.json")

    # 1. 设计交付
    for name in ["01_业务闭环流程图.png", "02_工单状态机.png", "03_技术架构图.png",
                 "04_数据飞轮图.png", "05_数据模型ER图.png", "06_思维导图.png"]:
        check(f"设计图存在：{name}", (DESIGN / name).exists())
    for name in ["技术方案（PRD）.md", "接口文档.md", "数据库设计.md",
                 "完整链路讲解.md", "MODEL_PROMPT_MATRIX.md"]:
        check(f"设计文档存在：{name}", (DESIGN / name).exists())

    # 2. 研发交付
    check("后端入口 run.py", (BACKEND / "run.py").exists())
    check("前端 index.html", (CODE / "frontend" / "index.html").exists())
    check("MCP Server", (BACKEND / "app" / "mcp" / "server.py").exists())
    check("MCP 路由", (BACKEND / "app" / "mcp" / "router.py").exists())
    check("ERP 样例数据", (DATA / "erp_inventory.json").exists())
    check("维修人员数据", (DATA / "technicians.json").exists())
    check("诊断样例 JSON", (DATA / "diagnosis_sample.json").exists())
    check("工具评测集 15 条",
          len((DATA / "golden_tool_cases.jsonl").read_text(encoding="utf-8").splitlines()) == 15,
          f"{len((DATA / 'golden_tool_cases.jsonl').read_text(encoding='utf-8').splitlines())} 条")

    # 3. 代码规范与状态机
    py_files = list((BACKEND / "app").rglob("*.py"))
    max_lines = max((count_lines(p) for p in py_files), default=0)
    check("单文件 ≤300 行", max_lines <= 300, f"最大 {max_lines} 行")

    from app import config
    from app.models import TRANSITIONS, WorkOrderStatus
    check("状态机 7 个状态", len(WorkOrderStatus) == 7, f"{len(WorkOrderStatus)} 个")
    check("已关闭为终态", TRANSITIONS[WorkOrderStatus.CLOSED] == [])
    check("已取消为终态", TRANSITIONS[WorkOrderStatus.CANCELLED] == [])
    check("派工权重合计 1.0", abs(sum(config.DISPATCH_WEIGHTS.values()) - 1.0) < 1e-9,
          str(config.DISPATCH_WEIGHTS))
    check("技师无派工审批权", "dispatch:approve" not in config.ROLE_PERMISSIONS["technician"])
    check("专家有知识发布权", "knowledge:publish" in config.ROLE_PERMISSIONS["expert"])

    # 4. 优化结果
    check("MCP 路由准确率 100%", tools.get("mcp_accuracy") == 1.0,
          f"{tools.get('mcp_accuracy')}")
    check("硬编码路由低于 MCP", tools.get("hardcoded_accuracy", 0) < tools.get("mcp_accuracy", 0),
          f"{tools.get('hardcoded_accuracy')} < {tools.get('mcp_accuracy')}")
    check("Stdio JSON-RPC 联通", tools.get("stdio_protocol_ok") is True)
    check("ERP 并发提升 ≥50%", erp.get("p95_improvement_pct", 0) >= 0.5,
          f"{erp.get('p95_improvement_pct')}")
    check("ERP 并发 P95 <100 ms", erp.get("concurrent_p95_ms", 9999) < 100,
          f"{erp.get('concurrent_p95_ms')} ms")
    check("优化报告存在", (OPT / "优化报告.md").exists())
    check("优化图表 3 张", len(list(OPT.glob("0*.png"))) >= 3,
          f"{len(list(OPT.glob('0*.png')))} 张")

    # 5. 知识飞轮
    knowledge_dir = DATA / "knowledge"
    check("知识版本或快照存在",
          (knowledge_dir / "current_version.json").exists() or bool(list(knowledge_dir.glob("snapshots/KV-*"))))
    check("知识案例文件存在", (knowledge_dir / "cases.json").exists())
    check("知识目录存在", knowledge_dir.exists())

    # 6. 测试交付
    check("人工测试记录", (TEST / "人工测试记录.md").exists())
    check("单元测试结果", (TEST / "单元测试结果.txt").exists())
    unit = (TEST / "单元测试结果.txt").read_text(encoding="utf-8", errors="ignore")
    check("单元测试 14 passed", "14 passed" in unit)
    check("端到端截图 ≥10 张", len(list((TEST / "测试图片").glob("*.png"))) >= 10,
          f"{len(list((TEST / '测试图片').glob('*.png')))} 张")
    check("截图脚本存在", (TEST / "截图脚本" / "screenshot_platform.py").exists())

    print("=" * 72)
    print("工单 03-4 交付验收清单")
    print("=" * 72)
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {detail}" if detail else ""))
    passed = sum(1 for _, ok, _ in checks if ok)
    print("-" * 72)
    print(f"合计：{passed}/{len(checks)} 项通过")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
