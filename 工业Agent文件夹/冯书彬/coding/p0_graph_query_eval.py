"""P0 专项评测二：五元组知识图谱关系查询正确率。

对应工单03-0 指标表「关系查询正确率 ≥95%」缺独立专项评测（核查报告 C5）。
口径：内存倒排索引代理（IN_MEMORY_QUINTUPLE_GRAPH_PROXY_FOR_NEO4J），无真实 Neo4j；
      主集测规范查询，另设 negative 拒答集与 variant 鲁棒性诊断集，避免自证式满分。
"""
from __future__ import annotations

import sys
from collections import defaultdict

from p0_eval_common import DATA, JsonIO, Metrics

GRAPH = DATA / "wo3_ke_graph.json"
OUT = DATA / "p0_graph_query_eval_result.json"
QTYPE_BY_REL = {"HAS_ROOT_CAUSE": "ROOT_CAUSE", "PREVENT_BY": "PREVENT", "REPAIR_BY": "REPAIR"}
REL_BY_QTYPE = {v: k for k, v in QTYPE_BY_REL.items()}


class GraphQueryEngine:
    """本地图谱查询代理：按 (规范化 head, relation) 建倒排，返回 tail 集合。"""

    def __init__(self, graph: dict) -> None:
        """参数 graph: wo3_ke_graph.json 解析后的字典（含 facts 列表）。"""
        self.facts = graph["facts"]
        self.index = defaultdict(set)
        for f in self.facts:
            self.index[(self._norm(f["head"]), f["relation"])].add(f["tail"])

    @staticmethod
    def _norm(arg: str) -> str:
        """规范化查询参数：去空白、去「案例」前缀、去句末标点。

        参数 arg: 原始查询参数。返回: 规范化字符串。
        """
        s = str(arg).strip()
        if s.startswith("案例"):
            s = s[2:].strip()
        return s.strip().rstrip("。.")

    def query(self, qtype: str, arg: str) -> list:
        """执行一类关系查询，返回排序后的 tail 列表或 ["NOT_FOUND"] / [计数字符串]。

        参数 qtype: ROOT_CAUSE / PREVENT / REPAIR / COUNT；arg: head 或 relation 名。
        返回: 字符串列表（确定性排序，便于逐条比对）。
        """
        if qtype == "COUNT":
            return [str(sum(1 for f in self.facts if f["relation"] == arg))]
        rel = REL_BY_QTYPE.get(qtype)
        if not rel:
            return ["NOT_FOUND"]
        tails = self.index.get((self._norm(arg), rel))
        return sorted(tails) if tails else ["NOT_FOUND"]


class GraphQueryDataset:
    """从 131 条 facts 自动生成查询集：规范主集 + 负向拒答集 + 鲁棒性变体集。"""

    def __init__(self, graph: dict) -> None:
        """参数 graph: 图谱字典；按 (head, relation) 聚合 tails 作为 golden。"""
        self.graph = graph
        self.agg = defaultdict(set)
        for f in graph["facts"]:
            self.agg[(f["head"], f["relation"])].add(f["tail"])

    @staticmethod
    def variant(head: str, i: int) -> str:
        """生成一条表述扰动；部分不可被引擎规范化，用于诚实暴露鲁棒性边界。

        参数 head: 原始查询参数；i: 序号。返回: 变体字符串。
        """
        s = str(head)
        if len(s) <= 3 and s.isdigit():
            return f"案例{s}" if i % 2 == 0 else f" {s} "
        if i % 3 == 0:
            return " " + s + " "
        if i % 3 == 1:
            return s.rstrip("。.")
        return "第" + s + "号案例"  # 不可规范化，预期查询失败

    def rows(self) -> list:
        """生成全部查询样本。

        返回: 含 id/group/qtype/arg/golden 的样本字典列表。
        """
        rows = []
        for i, ((head, rel), tails) in enumerate(sorted(self.agg.items()), 1):
            qtype, golden = QTYPE_BY_REL[rel], sorted(tails)
            rows.append({"id": f"GQ-M{i:03d}", "group": "main", "qtype": qtype,
                         "arg": head, "golden": golden})
            rows.append({"id": f"GQ-V{i:03d}", "group": "variant", "qtype": qtype,
                         "arg": self.variant(head, i), "golden": golden})
        for j, rel in enumerate(QTYPE_BY_REL, 1):
            n = sum(1 for f in self.graph["facts"] if f["relation"] == rel)
            rows.append({"id": f"GQ-C{j:03d}", "group": "main", "qtype": "COUNT",
                         "arg": rel, "golden": [str(n)]})
        for k in range(1, 9):
            rows.append({"id": f"GQ-N{k:03d}", "group": "negative",
                         "qtype": ["ROOT_CAUSE", "PREVENT", "REPAIR"][k % 3],
                         "arg": f"案例{90 + k}", "golden": ["NOT_FOUND"]})
        return rows


class GraphQueryEvaluator:
    """执行全量查询，分别统计主集正确率、负向拒答率、变体鲁棒性。"""

    def __init__(self, graph: dict = None, metrics: Metrics = None,
                 engine=None) -> None:
        """参数 graph: 图谱字典（默认从磁盘加载）；metrics: 指标聚合器；
        engine: 可选真实图查询引擎（None = 内存倒排代理，保持既有行为
        逐字不变；由 wo3_real_backends 注入时走真实 Neo4j Cypher）。
        """
        self.graph = graph or JsonIO.load(GRAPH)
        self.engine = engine if engine is not None else GraphQueryEngine(self.graph)
        self.dataset = GraphQueryDataset(self.graph)
        self.metrics = metrics or Metrics()

    def run(self, persist: bool = True) -> dict:
        """执行评测；persist=True 时落盘既有基线 JSON（默认行为不变）。
        返回: 含分组指标与逐条记录的汇总字典。
        """
        records = []
        for r in self.dataset.rows():
            pred = self.engine.query(r["qtype"], r["arg"])
            records.append({"id": r["id"], "group": r["group"], "qtype": r["qtype"],
                            "arg": r["arg"], "golden": r["golden"], "predicted": pred,
                            "correct": pred == r["golden"]})
        main = self.metrics.summarize([r for r in records if r["group"] == "main"])
        neg = self.metrics.summarize([r for r in records if r["group"] == "negative"])
        var = self.metrics.summarize([r for r in records if r["group"] == "variant"])
        hallucinated = sum(1 for r in records
                           if r["group"] == "negative" and r["predicted"] != ["NOT_FOUND"])
        # 真实引擎注入时如实标注后端标识，绝不把真实库结果冒充内存代理基线
        engine_id = getattr(self.engine, "backend_id",
                            "IN_MEMORY_QUINTUPLE_GRAPH_PROXY_FOR_NEO4J")
        report = {
            "schema": "p0.graph_query_eval/v1",
            "engine": engine_id,
            "source": "test/data/wo3_ke_graph.json（131 facts / 183 entities）",
            "relation_distribution": {rel: sum(1 for f in self.graph["facts"]
                                               if f["relation"] == rel)
                                      for rel in QTYPE_BY_REL},
            "dataset": {"main": main["total"], "negative": neg["total"],
                        "variant": var["total"], "total": len(records)},
            "metrics": {
                "main_accuracy": main["accuracy"], "main_correct": main["correct"],
                "main_total": main["total"],
                "negative_reject_accuracy": neg["accuracy"],
                "negative_hallucination_count": hallucinated,
                "variant_accuracy": var["accuracy"],
                "by_group": {"main": main["by_group"], "negative": neg["by_group"],
                             "variant": var["by_group"]},
            },
            "records": records,
            "limitations": [
                ("真实 Neo4j Cypher 参数化查询；精确 name 匹配对表述扰动零容错"
                 if engine_id.startswith("REAL_") else
                 "无真实 Neo4j / Cypher；查询为内存倒排代理"),
                "主集由 facts 自身生成，用于检验查询链路正确性与不编造，不代表真实自然语言问答",
                "variant 组含刻意不可规范化的表述，用于暴露边界，不计入主结论",
                "工单03-0「图纸识别≥95%」「诊断准确率≥90%」不在本评测范围，列 P1",
            ],
        }
        # 仅默认路径落盘既有基线；注入真实引擎的回归验证不覆盖历史文件
        if persist:
            JsonIO.dump(OUT, report)
        return report


class GraphQueryCli:
    """CLI 入口：执行关系查询评测并打印关键指标。"""

    @staticmethod
    def main() -> int:
        """运行图谱关系查询评测；成功返回 0。"""
        r = GraphQueryEvaluator().run()
        m = r["metrics"]
        print(f"关系查询评测 {r['dataset']['total']} 条 | 关系分布 {r['relation_distribution']}")
        print(f"主集正确率 = {m['main_accuracy']} ({m['main_correct']}/{m['main_total']}) "
              f"| 负向拒答 = {m['negative_reject_accuracy']} "
              f"| 幻觉 = {m['negative_hallucination_count']}")
        print(f"变体鲁棒性 = {m['variant_accuracy']}（不计入主结论）-> {OUT}")
        return 0


if __name__ == "__main__":
    sys.exit(GraphQueryCli.main())
