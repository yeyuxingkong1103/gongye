"""S2（T09 第三子步）真实 Neo4j 接入图谱评测器，重跑 main/negative/variant。

职责：
    1) 起一次性隔离 Neo4j 容器（继承 A3 已验证的生命周期，label 双保险自清理），
       灌入既有 131 条项目 Cypher（不改写磁盘资产、不碰任何既有容器）；
    2) 用与 p0_graph_query_eval 完全相同的 GraphQueryDataset.rows()（273 条）与
       pred==golden 判定，把查询执行层从「内存倒排」换成「真实参数化 Cypher」；
    3) 双轨对照：strict=真实库原生精确 name 匹配；norm=应用层 _norm 规范化 +
       隔离库内增设 norm_name 属性后查询（与代理语义对齐，仍走真实 Cypher）；
    4) 如实暴露 Cypher 建模把 tail 截断 60 字符等真实差异，对齐工单03-0「≥95%」。
用法: python s2_neo4j_retest.py    输出: test/data/s2_neo4j_retest.json
"""
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "coding"))
sys.path.insert(0, str(HERE))

from p0_eval_common import JsonIO, Metrics                    # noqa: E402
from p0_graph_query_eval import (GraphQueryDataset,          # noqa: E402
                                 GraphQueryEngine, QTYPE_BY_REL)
from a3_capability_probe import HttpJson, Neo4jProbe          # noqa: E402

DATA = ROOT / "test/data"
OUT = DATA / "s2_neo4j_retest.json"
GRAPH = DATA / "wo3_ke_graph.json"
BASELINE = DATA / "p0_graph_query_eval_result.json"
TARGET = 0.95          # 工单03-0「关系查询正确率 ≥95%」


class S2Container(Neo4jProbe):
    """S2 专用隔离 Neo4j 容器：沿用 A3 生命周期，仅改名/标签/端口/清理校验。

    参数: http_port/bolt_port 与 A3 探针错开，避免任何残留冲突。
    """
    NAME = "s2_neo4j_retest"
    LABEL = "s2.retest=true"

    def __init__(self, http_port: int = 7476, bolt_port: int = 7689) -> None:
        super().__init__(http_port, bolt_port)

    def cleanup(self) -> dict:
        """仅删除带 s2.retest label 的自建容器，双保险避免误删他人容器。"""
        rc, tag = self._docker(["inspect", self.NAME, "--format",
                                "{{index .Config.Labels \"s2.retest\"}}"])
        if rc == 0 and tag.strip() == "true":
            rc2, _ = self._docker(["rm", "-f", self.NAME])
            return {"removed": rc2 == 0, "label_verified": True}
        return {"removed": False, "label_verified": False,
                "note": "label 不匹配，未删除"}

    def node_names(self) -> list:
        """真实 Cypher 取出全部 Entity 节点 name（用于生成 norm_name 映射）。"""
        r = self.http.request("/db/neo4j/tx/commit", {"statements": [
            {"statement": "MATCH (n:Entity) RETURN n.name AS name"}]}, 90)
        body = r["body"]
        if not isinstance(body, dict) or body.get("errors"):
            return []
        return [d["row"][0] for d in body["results"][0]["data"]]

    def set_norm_names(self) -> dict:
        """在隔离库内给 Entity 增设 norm_name（应用层 _norm 值），真实 Cypher 批量写。

        说明: 仅改自建容器内节点属性，不改写 design/*.cypher 资产、不碰他人容器；
              目的是把代理的规范化语义搬到真实库侧，形成可对照的 norm 轨。
        """
        names = self.node_names()
        pairs = [{"name": n, "norm": GraphQueryEngine._norm(n)} for n in names]
        r = self.http.request("/db/neo4j/tx/commit", {"statements": [{
            "statement": ("UNWIND $pairs AS p "
                          "MATCH (n:Entity {name: p.name}) "
                          "SET n.norm_name = p.norm RETURN count(n) AS updated"),
            "parameters": {"pairs": pairs}}]}, 120)
        body = r["body"]
        ok = isinstance(body, dict) and not body.get("errors")
        return {"nodes": len(names), "ok": ok,
                "updated": body["results"][0]["data"][0]["row"][0]
                if ok and body["results"][0]["data"] else 0}


class CypherQueryEngine:
    """真实 Neo4j Cypher 查询引擎，实现与 GraphQueryEngine 相同的 query 接口。

    参数: http: 已带 Basic 认证的 HttpJson；track: 'strict' | 'norm'。
    返回: 排序后的 tail 列表 / ['NOT_FOUND'] / [计数字符串]，与代理可逐条比对。
    """
    REL_BY_QTYPE = {"ROOT_CAUSE": "HAS_ROOT_CAUSE", "PREVENT": "PREVENT_BY",
                    "REPAIR": "REPAIR_BY"}

    def __init__(self, http: HttpJson, track: str) -> None:
        self.http = http
        self.track = track
        self.calls = 0

    def _rows(self, cypher: str, params: dict) -> list:
        """执行一条参数化 Cypher，返回 row 列表（真实 HTTP tx）。"""
        r = self.http.request("/db/neo4j/tx/commit", {"statements": [
            {"statement": cypher, "parameters": params}]}, 90)
        self.calls += 1
        body = r["body"]
        if not isinstance(body, dict) or body.get("errors"):
            return []
        return [d["row"] for d in body["results"][0].get("data", [])]

    def query(self, qtype: str, arg: str) -> list:
        """按 qtype 翻译为真实参数化 Cypher；返回与代理引擎同构的结果。"""
        if qtype == "COUNT":
            rel = arg if arg in QTYPE_BY_REL else None
            if not rel:
                return ["NOT_FOUND"]
            rows = self._rows("MATCH ()-[r:%s]->() RETURN count(r) AS n" % rel, {})
            return [str(rows[0][0])] if rows else ["NOT_FOUND"]
        rel = self.REL_BY_QTYPE.get(qtype)
        if not rel:
            return ["NOT_FOUND"]
        if self.track == "norm":
            head = GraphQueryEngine._norm(arg)
            field = "norm_name"
        else:
            head, field = arg, "name"
        cypher = ("MATCH (a:Entity {%s: $h})-[r:%s]->(b:Entity) "
                  "RETURN DISTINCT b.name AS t ORDER BY t" % (field, rel))
        rows = self._rows(cypher, {"h": head})
        tails = sorted({row[0] for row in rows})   # 与代理 sorted(golden) 判定口径对齐
        return tails if tails else ["NOT_FOUND"]


class S2Evaluator:
    """用同一份 273 条 dataset 与 pred==golden 判定，逐轨重跑三集指标。

    参数: engine: 真实 Cypher 引擎；graph: wo3_ke_graph.json 解析结果。
    """
    def __init__(self, engine: CypherQueryEngine, graph: dict) -> None:
        self.engine = engine
        self.dataset = GraphQueryDataset(graph)

    def run(self) -> dict:
        """逐条真实查询 → 记录 → 三集 Metrics 汇总。"""
        records = []
        for r in self.dataset.rows():
            pred = self.engine.query(r["qtype"], r["arg"])
            records.append({"id": r["id"], "group": r["group"],
                            "qtype": r["qtype"], "arg": r["arg"],
                            "golden": r["golden"], "predicted": pred,
                            "correct": pred == r["golden"]})
        groups = {g: Metrics.summarize([x for x in records if x["group"] == g])
                  for g in ("main", "negative", "variant")}
        hallucinated = sum(1 for x in records
                           if x["group"] == "negative"
                           and x["predicted"] != ["NOT_FOUND"])
        mismatches = [{"id": x["id"], "group": x["group"], "arg": x["arg"][:30],
                       "golden": [str(v)[:60] for v in x["golden"]],
                       "predicted": [str(v)[:60] for v in x["predicted"]]}
                      for x in records if not x["correct"]]
        return {"track": self.engine.track, "cypher_calls": self.engine.calls,
                "dataset": {g: m["total"] for g, m in groups.items()},
                "metrics": {
                    "main_accuracy": groups["main"]["accuracy"],
                    "main_correct": groups["main"]["correct"],
                    "negative_reject_accuracy": groups["negative"]["accuracy"],
                    "negative_hallucination_count": hallucinated,
                    "variant_accuracy": groups["variant"]["accuracy"],
                    "by_group": {g: m["by_group"] for g, m in groups.items()}},
                "mismatch_count": len(mismatches),
                "mismatch_examples": mismatches[:12], "records": records}


class S2Report:
    """编排：起容器 → 灌库 → strict 轨 → 写 norm_name → norm 轨 → 清理 → 落证据。"""
    def run(self) -> dict:
        """真实执行并落盘，返回证据字典。"""
        container = S2Container()
        out = {"container": container.NAME, "image": container.IMAGE,
               "ports": "%d/%d" % (container.http_port, container.bolt_port)}
        out["ensure"] = container.ensure()
        out["ready"] = container.wait_ready()
        if not out["ready"]["ready"]:
            out["cleanup"] = container.cleanup()
            raise RuntimeError("Neo4j 容器未就绪: " + json.dumps(out["ready"]))
        try:
            out["load"] = container.load_graph()
            graph = JsonIO.load(GRAPH)
            strict_eng = CypherQueryEngine(container.http, "strict")
            out["strict"] = S2Evaluator(strict_eng, graph).run()
            out["norm_setup"] = container.set_norm_names()
            norm_eng = CypherQueryEngine(container.http, "norm")
            out["norm"] = S2Evaluator(norm_eng, graph).run()
            out["facts"] = container.query()   # A3 的 5 条真实图统计，佐证库内数据
        finally:
            out["cleanup"] = container.cleanup()
        base = JsonIO.load(BASELINE)
        report = {
            "schema": "s2.neo4j_retest/v1",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scope": "S2：真实 Neo4j 接入图谱评测器，重跑 main/negative/variant 三集",
            "target": TARGET,
            "baseline_proxy": {"engine": base["engine"],
                               "main_accuracy": base["metrics"]["main_accuracy"],
                               "negative_reject_accuracy":
                                   base["metrics"]["negative_reject_accuracy"],
                               "variant_accuracy": base["metrics"]["variant_accuracy"],
                               "dataset": base["dataset"]},
            "container": out,
            "tracks": {"strict": {k: v for k, v in out["strict"].items()
                                  if k not in ("records",)},
                       "norm": {k: v for k, v in out["norm"].items()
                                if k not in ("records",)}},
            "verdict": "REAL_NEO4J_RETEST_DONE",
            "boundaries": [
                "Cypher 资产把 tail 截断到 60 字符（1 条 80 字符 tail），真实返回值与代理 golden 会不一致，如实暴露",
                "strict 轨=真实库原生精确 name 匹配，无应用层容错；代理 variant 0.8702 的鲁棒性来自应用层 _norm",
                "norm 轨=在隔离容器内给节点增设 norm_name（应用层 _norm 值）后查询，语义对齐代理，仍走真实 Cypher",
                "一次性隔离容器 + norm_name 写入，测完按 label 校验 rm；他人容器 / 磁盘 Cypher 资产 / 产品代码 / git / 线上零改动",
                "dataset.rows() 与 pred==golden 判定逐字复用 p0_graph_query_eval，唯一变量是查询执行层",
            ]}
        # 逐条 records 单独落盘（不进主证据，避免文件过大但保证可复核）
        (DATA / "s2_retest_records.json").write_text(json.dumps(
            {"strict": out["strict"]["records"], "norm": out["norm"]["records"]},
            ensure_ascii=False, indent=2), encoding="utf-8")
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report


class Cli:
    """命令行入口：真实执行并打印两轨三集指标与基线对照。"""
    @staticmethod
    def main(argv: list) -> int:
        r = S2Report().run()
        b = r["baseline_proxy"]
        print("VERDICT=", r["verdict"], "cleanup=", r["container"]["cleanup"])
        print("BASELINE proxy main=%.4f neg=%.4f var=%.4f"
              % (b["main_accuracy"], b["negative_reject_accuracy"],
                 b["variant_accuracy"]))
        for name in ("strict", "norm"):
            t = r["tracks"][name]
            m = t["metrics"]
            print("%-7s main=%.4f(%d) neg=%.4f var=%.4f | calls=%d mismatch=%d "
                  ">=%.2f? %s" % (name, m["main_accuracy"],
                                  r["baseline_proxy"]["dataset"]["main"],
                                  m["negative_reject_accuracy"], m["variant_accuracy"],
                                  t["cypher_calls"], t["mismatch_count"], TARGET,
                                  "PASS" if m["main_accuracy"] >= TARGET else "FAIL"))
        print("nodes/relations=", r["container"]["facts"]["results"])
        return 0 if r["verdict"] == "REAL_NEO4J_RETEST_DONE" else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
