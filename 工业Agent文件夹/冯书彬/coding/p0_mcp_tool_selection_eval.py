"""P0 专项评测：硬编码工具表 vs MCP 动态发现 的 Tool Selection Accuracy 对比。

用途：补齐工单03-4「MCP Tool Selection Accuracy 对比报告」独立成文（核查报告 B4）。
口径：确定性本地词法代理（LOCAL_LEXICAL_SELECTION_PROXY_NO_LLM），无真实 LLM/MCP Server；
      样本与打分均从契约 keywords 出发，存在循环论证风险，另设 heldout 留出集界定边界。
设计：class 封装、零自由函数、可重复执行；逐条记录落盘 JSON 供复核。
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "design" / "contracts" / "tools"
V1 = TOOLS / "mcp_tools_v1.json"
V11 = TOOLS / "migrations" / "mcp_tools_v1_1.json"
OUT = ROOT / "test" / "data" / "p0_mcp_tool_selection_result.json"


class ContractLoader:
    """加载 v1.0 / v1.1 工具契约，并统计关键词文档频率用于打分降权。"""

    @staticmethod
    def load(path: Path) -> list:
        """读取契约 JSON 的 tools 列表并校验必填字段，返回工具定义列表。"""
        data = json.loads(path.read_text(encoding="utf-8"))
        for t in data["tools"]:
            if not {"name", "keywords", "readOnly", "requiresApproval"} <= set(t):
                raise ValueError(f"契约字段不全: {t.get('name')}")
        return data["tools"]

    @staticmethod
    def doc_freq(tools: list) -> dict:
        """统计每个关键词出现在多少个工具中，作为独占性权重分母。"""
        freq = Counter()
        for t in tools:
            for kw in set(t["keywords"]):
                freq[kw] += 1
        return dict(freq)


class SelectionDataset:
    """评测样本集：主集 44 条 + heldout 留出集 6 条，全部为真实工业场景表述。"""

    # (场景, 用户意图, 应调用的工具)。base=5工具×6；slang=车间黑话；new_tool=v1.1新增。
    MAIN = (
        ("base", "读一下 DP_INVERTER_01_DC_VOLT 测点的当前值", "scada_get_point"),
        ("base", "取 SCADA 实时母线电压快照做故障证据", "scada_get_point"),
        ("base", "采集三相电流测点的实时采样值", "scada_get_point"),
        ("base", "查一下 IGBT 温度数据点现在多少度", "scada_get_point"),
        ("base", "给我输出频率测点的最新读值", "scada_get_point"),
        ("base", "读取 SCADA 数据点的实时快照", "scada_get_point"),
        ("base", "查一下 SP-INV-IGBT-03 备件库存还有没有", "erp_query_inventory"),
        ("base", "ERP 里华东仓的 IGBT 模块剩多少数量", "erp_query_inventory"),
        ("base", "并发查询三个基地的安全库存", "erp_query_inventory"),
        ("base", "按料号查在库备件数量", "erp_query_inventory"),
        ("base", "仓库里这个备件还有库存吗", "erp_query_inventory"),
        ("base", "ERP 库存查询接口返回缺件预警了吗", "erp_query_inventory"),
        ("base", "给 EQ-PORT-CRANE-03 创建一张 ERR04 维修工单", "eam_create_workorder"),
        ("base", "在 EAM 里新建报修单并下发派工", "eam_create_workorder"),
        ("base", "提报一张故障维修单，优先级 P1", "eam_create_workorder"),
        ("base", "建单：主起升变频器过流，需要主管审批", "eam_create_workorder"),
        ("base", "EAM 创建工单后触发派工状态机", "eam_create_workorder"),
        ("base", "把这次诊断结果生成维修工单提报", "eam_create_workorder"),
        ("base", "领用 2 个 IGBT 模块并扣减库存", "erp_deduct_stock"),
        ("base", "办理备件出库，扣库存数量 1", "erp_deduct_stock"),
        ("base", "维修用料发放后消耗库存", "erp_deduct_stock"),
        ("base", "ERP 执行备件领用并扣减，需主管审批", "erp_deduct_stock"),
        ("base", "减库存：料号 SP-INV-IGBT-03 领用 1 件", "erp_deduct_stock"),
        ("base", "备件领用单批准后执行扣减", "erp_deduct_stock"),
        ("base", "跨仓调拨：把备件从华南仓转到华东仓", "erp_cross_warehouse_transfer"),
        ("base", "做一笔跨仓调货，确认 ETA 天数", "erp_cross_warehouse_transfer"),
        ("base", "生成移库转仓草稿，不要直接执行", "erp_cross_warehouse_transfer"),
        ("base", "异地库存调拨，从 West_China 到 East_China", "erp_cross_warehouse_transfer"),
        ("base", "跨仓调拨单须主管审批，状态 DRAFT", "erp_cross_warehouse_transfer"),
        ("base", "缺件调拨：把备件从 A 仓转到 B 仓", "erp_cross_warehouse_transfer"),
        ("slang", "汇川变频器跳红灯报04，先读一下母线电压测点", "scada_get_point"),
        ("slang", "备件柜里还有没有 IGBT，查下在库数量", "erp_query_inventory"),
        ("slang", "这台龙门吊报 ERR04，赶紧建单报修", "eam_create_workorder"),
        ("slang", "修完了，办备件领用并扣减库存", "erp_deduct_stock"),
        ("slang", "这边缺件，走跨仓调拨调货过来", "erp_cross_warehouse_transfer"),
        ("slang", "摇表打不住要换绕组，先查备件库存", "erp_query_inventory"),
        ("new_tool", "查一下 WO-20261127-03 工单现在到哪一步了", "eam_query_workorder_status"),
        ("new_tool", "工单状态查询，看看有没有闭环", "eam_query_workorder_status"),
        ("new_tool", "跟踪工单进度，看处理到哪一步", "eam_query_workorder_status"),
        ("new_tool", "查询工单状态和流转历史", "eam_query_workorder_status"),
        ("new_tool", "检索最近 24 小时的活跃告警事件", "scada_search_events"),
        ("new_tool", "按时间段查 ERR04 的历史告警记录", "scada_search_events"),
        ("new_tool", "SCADA 报警记录日志查询", "scada_search_events"),
        ("new_tool", "按告警等级检索故障事件", "scada_search_events"),
    )

    # 留出集：刻意不含任何契约 keywords，用于界定词法代理的泛化边界（不计入主结论）。
    HELD_OUT = (
        ("heldout", "看一下那张单子走到什么环节了", "eam_query_workorder_status"),
        ("heldout", "把最近的异常记录拉出来", "scada_search_events"),
        ("heldout", "那个点位现在是多少", "scada_get_point"),
        ("heldout", "还有货吗，够不够修", "erp_query_inventory"),
        ("heldout", "开一张维修派单", "eam_create_workorder"),
        ("heldout", "从别的地方挪一批过来", "erp_cross_warehouse_transfer"),
    )

    @classmethod
    def rows(cls) -> list:
        """返回全部样本字典列表（含 id / scenario / query / golden）。"""
        out = []
        for i, (scenario, query, golden) in enumerate(cls.MAIN + cls.HELD_OUT, 1):
            out.append({"id": f"TS{i:03d}", "scenario": scenario,
                        "query": query, "golden": golden})
        return out


class HardcodedSelector:
    """对照组：把工具名与触发词硬编码在 if/elif 里（不读契约，无法发现新工具）。"""

    RULES = (
        (("扣减", "领用", "出库", "消耗", "扣库存", "减库存", "用料", "发放"), "erp_deduct_stock"),
        (("调拨", "跨仓", "转仓", "调货", "移库", "异地库存"), "erp_cross_warehouse_transfer"),
        (("库存", "备件", "ERP", "料号", "在库", "缺件", "剩多少"), "erp_query_inventory"),
        (("测点", "SCADA", "实时", "电压", "电流", "母线", "温度", "频率", "采样", "读值"), "scada_get_point"),
        (("工单", "建单", "报修", "派工", "EAM", "维修单", "提报", "新建", "下发"), "eam_create_workorder"),
    )

    def select(self, query: str) -> str:
        """按固定优先级返回第一个命中的工具名；都不命中返回 UNKNOWN。

        参数 query: 用户意图文本。返回: 工具名或 UNKNOWN。
        """
        for keys, tool in self.RULES:
            if any(k in query for k in keys):
                return tool
        return "UNKNOWN"


class McpSelector:
    """实验组：从契约 tools/list 动态读取工具与 keywords，按词法重合度打分选择。"""

    def __init__(self, tools: list, loader: ContractLoader = None) -> None:
        """参数 tools: 契约工具定义列表（可含新增工具）；loader: 文档频率统计器。"""
        self.tools = tools
        self.loader = loader or ContractLoader()
        self.freq = self.loader.doc_freq(tools)

    def score(self, tool: dict, query: str) -> float:
        """计算单个工具对 query 的匹配分；长关键词加权，跨工具共用词降权。

        参数 tool: 工具定义；query: 用户意图文本。返回: 非负浮点分。
        """
        return sum(len(kw) / self.freq.get(kw, 1)
                   for kw in tool["keywords"] if kw in query)

    def select(self, query: str) -> str:
        """返回得分最高的工具；零分或全 UNKNOWN 时返回 UNKNOWN。

        参数 query: 用户意图文本。返回: 工具名或 UNKNOWN（并列按工具名排序保证确定性）。
        """
        ranked = sorted(((self.score(t, query), t["name"]) for t in self.tools),
                        key=lambda x: (-x[0], x[1]))
        return ranked[0][1] if ranked and ranked[0][0] > 0 else "UNKNOWN"


class SelectionEvaluator:
    """对给定选择器跑全量样本，计算总体/分场景/分工具指标。"""

    @staticmethod
    def evaluate(selector, rows: list) -> dict:
        """执行选择并聚合指标。

        参数 selector: 具 select(query) 的对象；rows: 样本列表。
        返回: 含 accuracy、by_scenario、per_tool、records 的字典。
        """
        records = []
        for r in rows:
            pred = selector.select(r["query"])
            records.append({"id": r["id"], "scenario": r["scenario"],
                            "query": r["query"], "golden": r["golden"],
                            "predicted": pred, "correct": pred == r["golden"]})
        main = [x for x in records if x["scenario"] != "heldout"]
        held = [x for x in records if x["scenario"] == "heldout"]
        by_scenario = {}
        for s in sorted({x["scenario"] for x in records}):
            part = [x for x in records if x["scenario"] == s]
            by_scenario[s] = {"total": len(part),
                              "correct": sum(x["correct"] for x in part),
                              "accuracy": round(sum(x["correct"] for x in part) / len(part), 4)}
        tp, fp, fn = defaultdict(int), defaultdict(int), defaultdict(int)
        for x in main:
            if x["correct"]:
                tp[x["golden"]] += 1
            else:
                fn[x["golden"]] += 1
                fp[x["predicted"]] += 1
        per_tool = {}
        for t in sorted(set(tp) | set(fp) | set(fn)):
            prec = tp[t] / (tp[t] + fp[t]) if tp[t] + fp[t] else 0.0
            rec = tp[t] / (tp[t] + fn[t]) if tp[t] + fn[t] else 0.0
            per_tool[t] = {"tp": tp[t], "fp": fp[t], "fn": fn[t],
                           "precision": round(prec, 4), "recall": round(rec, 4)}
        return {"accuracy": round(sum(x["correct"] for x in main) / len(main), 4),
                "main_total": len(main), "main_correct": sum(x["correct"] for x in main),
                "heldout_accuracy": round(sum(x["correct"] for x in held) / len(held), 4),
                "by_scenario": by_scenario, "per_tool": per_tool, "records": records}


class EvalCli:
    """CLI 入口：跑两组对比、生成汇总并落盘 JSON。"""

    @staticmethod
    def run() -> dict:
        """执行完整评测。返回: 汇总字典（同时写入 OUT）。"""
        loader = ContractLoader()
        v1, v11 = loader.load(V1), loader.load(V11)
        rows = SelectionDataset.rows()
        hard = SelectionEvaluator.evaluate(HardcodedSelector(), rows)
        mcp = SelectionEvaluator.evaluate(McpSelector(v11, loader), rows)
        delta = round((mcp["accuracy"] - hard["accuracy"]) * 100, 2)
        report = {
            "schema": "p0.mcp_tool_selection/v1",
            "engine": "LOCAL_LEXICAL_SELECTION_PROXY_NO_LLM",
            "note": "确定性词法代理，非真实 LLM 工具选择；样本基于契约 keywords 构造，存在循环论证风险",
            "contracts": {"v1.0_tools": len(v1), "v1.1_tools": len(v11),
                          "v1.1_added": [t["name"] for t in v11 if t["name"] not in
                                         {x["name"] for x in v1}]},
            "dataset": {"main": len([r for r in rows if r["scenario"] != "heldout"]),
                        "heldout": len([r for r in rows if r["scenario"] == "heldout"]),
                        "scenarios": dict(Counter(r["scenario"] for r in rows))},
            "hardcoded": hard, "mcp_dynamic": mcp,
            "comparison": {"accuracy_delta_pp": delta,
                           "new_tool_hardcoded": hard["by_scenario"].get("new_tool"),
                           "new_tool_mcp": mcp["by_scenario"].get("new_tool")},
            "limitations": [
                "无真实 MCP Server / LLM；动态发现由读取契约 JSON 模拟",
                "词法打分无法处理 heldout 中的同义改写，两选择器均失效",
                "主集与契约 keywords 同源，准确率仅证明'新增工具可被动态覆盖'，不等价于真实工具选择能力",
                "接入真实 MCP Server 后须以 tools/list 描述 + 真实 LLM 重测",
            ],
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report

    @staticmethod
    def main() -> int:
        """打印关键指标并返回退出码（两组均产出结果即为 0）。"""
        r = EvalCli.run()
        print(f"主集 {r['dataset']['main']} 条 / 留出集 {r['dataset']['heldout']} 条")
        print(f"硬编码    accuracy={r['hardcoded']['accuracy']}  "
              f"new_tool={r['hardcoded']['by_scenario'].get('new_tool')}  "
              f"heldout={r['hardcoded']['heldout_accuracy']}")
        print(f"MCP动态   accuracy={r['mcp_dynamic']['accuracy']}  "
              f"new_tool={r['mcp_dynamic']['by_scenario'].get('new_tool')}  "
              f"heldout={r['mcp_dynamic']['heldout_accuracy']}")
        print(f"差值: +{r['comparison']['accuracy_delta_pp']} pp -> {OUT}")
        return 0


if __name__ == "__main__":
    sys.exit(EvalCli.main())
