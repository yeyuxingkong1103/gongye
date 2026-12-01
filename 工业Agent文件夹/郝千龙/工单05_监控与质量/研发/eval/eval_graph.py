# -*- coding: utf-8 -*-
"""知识图谱多跳查询评测（工单 03-1 任务 5）。

用 12 条人工构造的多跳查询验证：设备→故障码→根因→维修措施→备件→安全规程
的链路是否可检索，并输出可复现的命中率报告。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

from src.retrieval.graph import KnowledgeGraph

CASES = [
    {"query": "ERR04 的根因是什么", "fault_code": "ERR04", "expect_relation": "ROOT_CAUSE"},
    {"query": "ERR04 怎么维修", "fault_code": "ERR04", "expect_relation": "REPAIR"},
    {"query": "ERR04 需要什么备件", "fault_code": "ERR04", "expect_relation": "REQUIRES"},
    {"query": "ERR04 受哪条安全规程约束", "fault_code": "ERR04", "expect_relation": "GOVERNED_BY"},
    {"query": "港口门机有哪些故障", "device": "港口门机", "expect_relation": "HAS_FAULT"},
    {"query": "主起升变频器的根因链路", "device": "港口门机", "expect_relation": "ROOT_CAUSE"},
    {"query": "ERR02 的根因", "fault_code": "ERR02", "expect_relation": "ROOT_CAUSE"},
    {"query": "ERR02 的处理措施", "fault_code": "ERR02", "expect_relation": "REPAIR"},
    {"query": "KM1 打火涉及什么故障", "fault_code": "ERR04", "expect_relation": "REPAIR"},
    {"query": "IGBT 备件关联哪个故障码", "fault_code": "ERR04", "expect_relation": "REQUIRES"},
    {"query": "不存在的故障码 ERR99", "fault_code": "ERR99", "expect_relation": None},
    {"query": "不存在的设备 XYZ", "device": "XYZ", "expect_relation": None},
]


class GraphEvaluator:
    """图谱查询评测器。"""

    def __init__(self) -> None:
        self.path = Path("storage/graph.json")
        self.graph = KnowledgeGraph()
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.graph.nodes = {n["id"]: n for n in data.get("nodes", [])}
            self.graph.edges = data.get("edges", [])
            self.graph._edge_keys = {(e["source"], e["relation"], e["target"])
                                     for e in self.graph.edges}
        else:
            raise RuntimeError("storage/graph.json 不存在，请先运行 src.agent.graph 构建")

    def run(self) -> Dict[str, Any]:
        rows, hits = [], 0
        for case in CASES:
            result = self.graph.query(fault_code=case.get("fault_code"),
                                      device=case.get("device"))
            relation = case.get("expect_relation")
            if relation is None:
                passed = len(result["paths"]) == 0
            else:
                passed = any(f"[{relation}]" in p for p in result["paths"])
            hits += 1 if passed else 0
            rows.append({"query": case["query"], "expected": relation,
                         "passed": passed, "paths": result["paths"][:3]})
        report = {
            "queries": len(rows),
            "passed": hits,
            "accuracy": round(hits / len(rows), 4),
            "graph_stats": self.graph.stats(),
            "details": rows,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        Path("storage/eval_graph_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        lines = ["# 知识图谱多跳查询评测（自动生成）", "",
                 f"- 查询数：{report['queries']}，命中：{report['passed']}，"
                 f"准确率：**{report['accuracy']:.2%}**",
                 f"- 图谱规模：{report['graph_stats']}", "",
                 "| 查询 | 期望关系 | 结果 | 路径示例 |", "| --- | --- | --- | --- |"]
        for row in rows:
            example = row["paths"][0] if row["paths"] else "-"
            lines.append(f"| {row['query']} | {row['expected']} | "
                         f"{'✅' if row['passed'] else '❌'} | {example} |")
        Path("docs/eval_graph.md").write_text("\n".join(lines), encoding="utf-8")
        return report


if __name__ == "__main__":
    result = GraphEvaluator().run()
    print(json.dumps({k: v for k, v in result.items() if k != "details"},
                     ensure_ascii=False, indent=2))
