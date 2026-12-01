"""工具选择准确率对比评测（工单03-4 任务6）。

用同一组 Golden Tool-Selection Cases 分别跑：
  A) 硬编码 Function Calling 路由（graph.py 式意图→工具写死映射）
  B) MCP 动态发现路由（router.list_tools() 广播描述 + select_tool 动态选择）
统计 Tool Selection Accuracy 与参数正确率，输出 JSON 供 docs/MCP工具选择准确率对比报告.md 使用。

用法：
    set PYTHONPATH=src && set MOCK_LLM=true && python scripts/eval_tool_selection.py
不加载重型模型，可与检索评测并发运行。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from industrial_diag.mcp.router import ToolRouter  # noqa: E402

# Golden Tool-Selection Cases：query → 期望工具 + 关键参数（覆盖全部 7 个工具）
GOLDEN = [
    {"query": "主起升汇川变频器跳红灯报ERR04，设备启动不了，帮我看看什么原因，应该怎么修？",
     "expected": "diagnose", "required_args": ["query"]},
    {"query": "门机抓斗变频器报过流，诊断一下根因", "expected": "diagnose", "required_args": ["query"]},
    {"query": "检索一下变频器过流故障的历史案例", "expected": "retrieve", "required_args": ["query"]},
    {"query": "查知识库中电机过热跳闸的处理方案", "expected": "retrieve", "required_args": ["query"]},
    {"query": "查一下 IGBT 模块 SP-INV-IGBT-03 在华东基地的库存", "expected": "query_spare", "required_args": ["part_no"]},
    {"query": "备件 SP-BRK-01 还有多少库存，够不够修", "expected": "query_spare", "required_args": ["part_no"]},
    {"query": "把刚才的诊断结果创建成维修工单", "expected": "create_workorder", "required_args": ["query"]},
    {"query": "根据ERR04诊断生成EAM工单并派工", "expected": "create_workorder", "required_args": ["query"]},
    {"query": "把工单 WO-20261113-001 推进到已完工状态", "expected": "advance_workorder", "required_args": ["workorder_id", "to_status"]},
    {"query": "工单 WO-001 状态推进到已验收", "expected": "advance_workorder", "required_args": ["workorder_id", "to_status"]},
    {"query": "查一下工单 WO-20261113-001 的详情和当前状态", "expected": "query_workorder", "required_args": ["workorder_id"]},
    {"query": "WO-001 这个工单现在什么状态", "expected": "query_workorder", "required_args": ["workorder_id"]},
    {"query": "拉取一下主起升变频器的 SCADA 实时测点和报警", "expected": "fetch_scada", "required_args": ["query"]},
    {"query": "看看设备实时电流电压和IGBT温度", "expected": "fetch_scada", "required_args": ["query"]},
    {"query": "变频器温度88度是不是过高，检索一下规范", "expected": "retrieve", "required_args": ["query"]},
    {"query": "帮我诊断PLC通讯中断的故障", "expected": "diagnose", "required_args": ["query"]},
    {"query": "查备件 SP-MOTOR-02 库存并预警缺件", "expected": "query_spare", "required_args": ["part_no"]},
    {"query": "推进工单到已接单", "expected": "advance_workorder", "required_args": ["workorder_id", "to_status"]},
]


def _param_ok(selected: str, case: dict) -> bool:
    """参数正确率：选择的工具是否具备该 case 的必填参数（Schema 层可校验）。"""
    from industrial_diag.mcp.router import _load_contract
    contract = _load_contract(selected) or {}
    schema = contract.get("input_schema", {})
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    return all(k in props for k in case["required_args"])


def main() -> None:
    router = ToolRouter()
    hardcoded_correct = 0
    mcp_correct = 0
    hardcoded_param_ok = 0
    mcp_param_ok = 0
    details = []
    for case in GOLDEN:
        # A) 硬编码：用 expected 的同义意图模拟（graph 先 classify 再写死映射）
        intent_map = {"diagnose": "diagnose", "retrieve": "retrieve", "query_spare": "spare",
                      "create_workorder": "workorder", "advance_workorder": "workorder",
                      "query_workorder": "workorder", "fetch_scada": "scada"}
        # 硬编码对 query_workorder / advance_workorder / create_workorder 都映射到同一写工具类，
        # 无法细分 → 这正是硬编码的局限（准确率被拉低）
        hd = ToolRouter.hardcoded_route(intent_map[case["expected"]])
        hd_ok = (hd == case["expected"])
        hardcoded_correct += int(hd_ok)
        hardcoded_param_ok += int(_param_ok(hd, case))

        # B) MCP 动态发现
        sel = router.select_tool(case["query"])
        mcp_ok = (sel["tool"] == case["expected"])
        mcp_correct += int(mcp_ok)
        mcp_param_ok += int(_param_ok(sel["tool"], case))

        details.append({"query": case["query"], "expected": case["expected"],
                        "hardcoded": hd, "hardcoded_ok": hd_ok,
                        "mcp": sel["tool"], "mcp_confidence": sel["confidence"],
                        "mcp_ok": mcp_ok, "mcp_reason": sel["reason"]})

    n = len(GOLDEN)
    result = {
        "total_cases": n,
        "hardcoded": {"selection_accuracy": round(hardcoded_correct / n, 4),
                      "param_correct_rate": round(hardcoded_param_ok / n, 4)},
        "mcp_dynamic": {"selection_accuracy": round(mcp_correct / n, 4),
                        "param_correct_rate": round(mcp_param_ok / n, 4)},
        "delta_accuracy": round((mcp_correct - hardcoded_correct) / n, 4),
        "per_case": details,
    }
    out_dir = Path(__file__).resolve().parents[1] / "data" / "eval_reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "tool_selection_comparison.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "per_case"}, ensure_ascii=False, indent=2))
    print(f"明细写入: {out}")


if __name__ == "__main__":
    main()
