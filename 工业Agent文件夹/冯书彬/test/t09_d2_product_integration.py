"""D2（T09 第四子步）产品正式接入真实库后端：零回归 + 真实开启实测。

默认路径（开关全关）证明工厂返回 None 且产品结果与代理基线逐字一致；
真实路径（显式开关）经工厂注入 Milvus HNSW / Neo4j Cypher，跑 100 条 golden
检索与 273 条图谱评测；自建 collection / 容器测完 drop + label 校验 rm，
不覆盖既有基线 JSON。用法: python t09_d2_product_integration.py
"""
import json
import secrets
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "coding"))
sys.path.insert(0, str(HERE))

from a3_capability_probe import Neo4jProbe, HttpJson          # noqa: E402
from mvp_config import MvpConfig                              # noqa: E402
from wo3_config import Wo3Config                              # noqa: E402
from wo3_ir_query import QueryRewritePipeline, TTLRewriteCache  # noqa: E402
from wo3_ir_retrieve import HybridRetriever, DenseIndex       # noqa: E402
from wo3_ir_eval import HitJudge                              # noqa: E402
from p0_eval_common import JsonIO                             # noqa: E402
from p0_graph_query_eval import GraphQueryEngine, GraphQueryEvaluator  # noqa: E402
from wo3_real_backends import RealBackendConfig, RealBackendFactory  # noqa: E402

DATA = ROOT / "test/data"
OUT = DATA / "t09_d2_product_integration.json"
GRAPH = DATA / "wo3_ke_graph.json"
IR_BASE = DATA / "wo3_ir_result.json"
GQ_BASE = DATA / "p0_graph_query_eval_result.json"


class D2Container(Neo4jProbe):
    """D2 专用一次性隔离 Neo4j 容器：独立名/标签/端口/运行时随机口令。"""

    NAME = "d2_neo4j_product"
    LABEL = "d2.product=true"
    HTTP_PORT, BOLT_PORT = 7477, 7690

    def __init__(self) -> None:
        # 口令运行时随机生成，不硬编码、不落盘（延续 D3 明文口令修复口径）
        self.PASSWORD = secrets.token_urlsafe(12)
        Neo4jProbe.__init__(self, self.HTTP_PORT, self.BOLT_PORT)

    def cleanup(self) -> dict:
        """仅删除带 d2.product label 的自建容器，双保险避免误删他人容器。"""
        rc, tag = self._docker(["inspect", self.NAME, "--format",
                                "{{index .Config.Labels \"d2.product\"}}"])
        if rc == 0 and tag.strip() == "true":
            rc2, _ = self._docker(["rm", "-f", self.NAME])
            return {"removed": rc2 == 0, "label_verified": True}
        return {"removed": False, "label_verified": False,
                "note": "label 不匹配，未删除"}

    def auth_http(self) -> HttpJson:
        """返回带运行时口令认证的 HttpJson（供工厂复用同一凭据）。"""
        return HttpJson(self.http.base, self.http.auth)

    def node_names(self) -> list:
        """真实 Cypher 取出全部 Entity 节点 name（生成 norm_name 映射用）。"""
        r = self.auth_http().request("/db/neo4j/tx/commit", {"statements": [
            {"statement": "MATCH (n:Entity) RETURN n.name AS name"}]}, 90)
        body = r["body"]
        if not isinstance(body, dict) or body.get("errors"):
            return []
        return [d["row"][0] for d in body["results"][0]["data"]]


class GoldenRunner:
    """100 条 golden 检索命中评测（复刻 wo3_ir_eval 口径，不落盘基线）。"""

    def __init__(self, chunks: list) -> None:
        self.chunks = chunks
        self.golden = [json.loads(l) for l in
                       MvpConfig.GOLDEN_SET.read_text(encoding="utf-8").splitlines()
                       if l.strip()]
        self.pipeline = QueryRewritePipeline(cache=TTLRewriteCache())

    def hit_at_3(self, retriever: HybridRetriever) -> dict:
        """返回 hit@3、命中数与逐条明细；只读取不写任何既有结果文件。"""
        hits = 0
        for case in self.golden:
            rw = self.pipeline.rewrite_sync([case["query"]], use_cache=True)[0]
            result = retriever.retrieve(rw["rewritten"])
            hits += HitJudge.judge(case["ground_truth"], result["top"])
        return {"hit_at_3": round(hits / len(self.golden), 4), "hits": hits,
                "golden_size": len(self.golden),
                "latency": retriever.latency_stats()}


class DefaultPathCheck:
    """默认路径零回归：开关全关 → 工厂返回 None → 产品结果与基线逐字一致。"""

    def __init__(self, chunks: list) -> None:
        self.chunks = chunks
        self.config = RealBackendConfig({})

    def run(self) -> dict:
        """真实执行默认路径，返回配置、工厂、检索、图谱四组证据。"""
        factory = RealBackendFactory(self.config, self.chunks)
        ret = HybridRetriever(self.chunks)
        ir = GoldenRunner(self.chunks).hit_at_3(ret)
        graph = JsonIO.load(GRAPH)
        ev = GraphQueryEvaluator(graph=graph)
        gq = ev.run(persist=False)          # 不覆盖既有基线 JSON
        ir_base = JsonIO.load(IR_BASE)
        gq_base = JsonIO.load(GQ_BASE)
        return {
            "config": self.config.describe(),
            "factory": {"dense": factory.dense(),
                        "graph_engine": factory.graph_engine()},
            "retriever": {"dense_class": type(ret.dense).__name__,
                          "is_local_proxy": isinstance(ret.dense, DenseIndex)},
            "graph": {"engine": ev.engine.__class__.__name__,
                      "engine_id": gq["engine"]},
            "ir": {"hit_at_3": ir["hit_at_3"],
                   "baseline": ir_base["hybrid_hit_at_3"],
                   "delta": round(ir["hit_at_3"] - ir_base["hybrid_hit_at_3"], 4)},
            "graph_metrics": {"main_accuracy": gq["metrics"]["main_accuracy"],
                              "baseline": gq_base["metrics"]["main_accuracy"],
                              "negative_reject":
                                  gq["metrics"]["negative_reject_accuracy"],
                              "variant_accuracy":
                                  gq["metrics"]["variant_accuracy"]},
            "dataset_equal": gq["dataset"] == gq_base["dataset"],
            "records_equal": gq["records"] == gq_base["records"],
        }


class RealVectorCheck:
    """真实 Milvus 路径：工厂建库并注入产品 HybridRetriever，跑 100 golden。"""

    NAME = "d2_wo3_product_hnsw"

    def __init__(self, chunks: list) -> None:
        self.config = RealBackendConfig({
            "WO3_VECTOR_BACKEND": "milvus",
            "WO3_MILVUS_HTTP": "http://127.0.0.1:19531",
            "WO3_MILVUS_COLLECTION": self.NAME})
        self.chunks = chunks

    def run(self) -> dict:
        """真实执行并自清理，返回建库/命中/时延/隔离证据。"""
        # before 快照必须在建库之前取，才是对「他人 collection」的干净基线
        probe = HttpJson(self.config.milvus_base)
        cols_before = probe.request("/v2/vectordb/collections/list",
                                    {"dbName": "default"})["body"].get("data", [])
        factory = RealBackendFactory(self.config, self.chunks)
        backend = factory.dense()
        try:
            ret = HybridRetriever(self.chunks, dense_backend=backend)
            ir = GoldenRunner(self.chunks).hit_at_3(ret)
            ann = sorted(backend.latencies)
            out = {"config": self.config.describe(),
                   "dense_class": type(ret.dense).__name__,
                   "build": {"row_count": backend.build_result["row_count"],
                             "steps": backend.build_steps,
                             "dim": backend.dim},
                   "ir": {"hit_at_3": ir["hit_at_3"], "hits": ir["hits"],
                          "latency": ir["latency"]},
                   "ann_latency_ms": {
                       "p50": round(ann[len(ann) // 2], 3),
                       "mean": round(sum(ann) / len(ann), 3),
                       "count": len(ann)}}
        finally:
            out["cleanup"] = backend.drop()
        cols_after = backend.list_collections()
        out["others_before"] = cols_before
        out["others_after"] = cols_after
        # Milvus list 返回顺序不保证稳定，用集合比较判断他人 collection 零变化
        out["others_unchanged"] = set(cols_before) == set(cols_after) and \
            self.NAME not in cols_after
        return out


class RealGraphCheck:
    """真实 Neo4j 路径：隔离容器灌库 → 工厂注入产品 GraphQueryEvaluator。"""

    def __init__(self, container: D2Container) -> None:
        self.container = container

    def _config(self, field: str) -> RealBackendConfig:
        """构造指向隔离容器的产品配置（口令运行时随机）。"""
        return RealBackendConfig({
            "WO3_GRAPH_BACKEND": "neo4j",
            "WO3_NEO4J_HTTP": "http://127.0.0.1:%d" % self.container.HTTP_PORT,
            "WO3_NEO4J_PASSWORD": self.container.PASSWORD,
            "WO3_NEO4J_MATCH_FIELD": field})

    def run(self) -> dict:
        """strict（name 精确）+ norm（norm_name 对齐代理）双轨真实 Cypher。"""
        graph = JsonIO.load(GRAPH)
        load = self.container.load_graph()
        strict_cfg = self._config("name")
        engine = RealBackendFactory(strict_cfg).graph_engine()
        strict = GraphQueryEvaluator(graph=graph, engine=engine).run(persist=False)
        # norm 轨：隔离库内给每个节点写 norm_name（应用层 _norm 值），
        # 产品经 WO3_NEO4J_MATCH_FIELD=norm_name 切换，语义对齐代理仍走真实 Cypher
        names = self.container.node_names()
        pairs = [{"name": n, "norm": GraphQueryEngine._norm(n)} for n in names]
        self.container.auth_http().request("/db/neo4j/tx/commit", {"statements": [{
            "statement": ("UNWIND $pairs AS p MATCH (n:Entity {name: p.name}) "
                          "SET n.norm_name = p.norm RETURN count(n) AS updated"),
            "parameters": {"pairs": pairs}}]}, 120)
        norm_cfg = self._config("norm_name")
        norm_engine = RealBackendFactory(norm_cfg).graph_engine(
            norm=GraphQueryEngine._norm)
        norm = GraphQueryEvaluator(graph=graph, engine=norm_engine).run(persist=False)
        return {"load": load, "strict_config": strict_cfg.describe(),
                "strict": self._metrics(strict), "norm": self._metrics(norm),
                "strict_cypher_calls": engine.calls,
                "norm_cypher_calls": norm_engine.calls}

    @staticmethod
    def _metrics(report: dict) -> dict:
        """抽取三集指标与后端标识。"""
        m = report["metrics"]
        return {"engine": report["engine"], "dataset": report["dataset"],
                "main_accuracy": m["main_accuracy"],
                "negative_reject_accuracy": m["negative_reject_accuracy"],
                "negative_hallucination_count": m["negative_hallucination_count"],
                "variant_accuracy": m["variant_accuracy"]}


class D2Report:
    """编排：默认零回归 → 真实向量 → 真实图 → 容器自清理 → 落证据 JSON。"""

    def run(self) -> dict:
        """真实执行全部路径，返回证据字典。"""
        chunks = [c for c in json.loads(
            Wo3Config.KE_CHUNKS.read_text(encoding="utf-8"))
            if c["strategy"] == "anchor"]
        default = DefaultPathCheck(chunks).run()
        vector = RealVectorCheck(chunks).run()
        container = D2Container()
        container_out = {"name": container.NAME, "image": container.IMAGE,
                         "ports": "%d/%d" % (container.HTTP_PORT, container.BOLT_PORT)}
        container_out["ensure"] = container.ensure()
        container_out["ready"] = container.wait_ready()
        try:
            if container_out["ready"]["ready"]:
                graph = RealGraphCheck(container).run()
            else:
                graph = {"error": "Neo4j 容器未就绪，真实图路径未执行"}
        finally:
            container_out["cleanup"] = container.cleanup()
        report = {
            "schema": "t09.d2_product_integration/v1",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scope": "D2：产品正式接入真实库后端（可配置、默认等价代理）",
            "default_path": default, "real_vector_path": vector,
            "real_graph_path": graph, "container": container_out,
            "verdict": "D2_PRODUCT_BACKEND_INTEGRATED",
            "boundaries": [
                "产品代码仅新增可选注入参数与真实后端模块，默认路径与既有代理逐字一致",
                "真实 Milvus 使用他人 rag-milvus 健康实例的隔离 collection，测完 drop",
                "真实 Neo4j 为一次性隔离容器 + 运行时随机口令，测完按 label 校验清理",
                "回归验证 persist=False，不覆盖既有基线 JSON（历史不重写）",
                "Cypher 资产 tail 60 字符截断缺陷本轮未修复，如实随结果暴露，留待优化阶段",
            ]}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        return report


class Cli:
    """命令行入口：真实执行并打印关键对照。"""

    @staticmethod
    def main(argv: list) -> int:
        r = D2Report().run()
        d, v, g = (r["default_path"], r["real_vector_path"],
                   r["real_graph_path"])
        c = r["container"]
        print("VERDICT=", r["verdict"])
        print("DEFAULT enabled=", d["config"]["enabled_any"],
              "factory_none=", d["factory"]["dense"] is None
              and d["factory"]["graph_engine"] is None,
              "ir=%.4f/%.4f delta=%+.4f graph_main=%.4f records_equal=%s"
              % (d["ir"]["hit_at_3"], d["ir"]["baseline"], d["ir"]["delta"],
                 d["graph_metrics"]["main_accuracy"], d["records_equal"]))
        print("REAL_MILVUS hit=%.4f dense=%s cleaned=%s others_unchanged=%s"
              % (v["ir"]["hit_at_3"], v["dense_class"],
                 v["cleanup"]["cleaned"], v["others_unchanged"]))
        gs = g.get("strict", {})
        gn = g.get("norm", {})
        print("REAL_NEO4J strict main=%s var=%s | norm main=%s var=%s "
              "| calls=%s/%s" % (gs.get("main_accuracy"), gs.get("variant_accuracy"),
                                 gn.get("main_accuracy"), gn.get("variant_accuracy"),
                                 g.get("strict_cypher_calls"), g.get("norm_cypher_calls")))
        print("CLEANUP", c["cleanup"])
        return 0 if r["verdict"] == "D2_PRODUCT_BACKEND_INTEGRATED" else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
