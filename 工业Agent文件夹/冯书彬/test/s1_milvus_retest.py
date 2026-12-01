"""S1（T09 第二子步）真实 Milvus HNSW 接入工单03 混合检索评测器。

职责：
    1) 在真实 Milvus 2.5.4（A3 已验证健康端点 19531）建隔离临时 collection，
       灌入 228 条 anchor 语料的 1024 维 CharHashEmbedder 向量（HNSW/COSINE）；
    2) 以「单变量替换」把产品 HybridRetriever 的 DenseIndex 换成真实 Milvus ANN，
       Query 改写 / BM25 / RRF / Rerank / 安全增强 / HitJudge 全部沿用产品代码；
    3) 同进程复跑「内存穷举代理」与「真实 Milvus」两组，重测 100 条 golden 的
       hybrid_hit_at_3、全链路时延、ANN 单路时延，与既有基线 0.96 严格对照；
    4) 测完 drop 自建 collection，绝不触碰他人 rag_* collection / 产品代码 / git / 线上。
用法: python s1_milvus_retest.py    输出: test/data/s1_milvus_retest.json
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "coding"))   # 载入产品模块（mvp_* / wo3_*）
sys.path.insert(0, str(HERE))              # 载入同目录探针（HttpJson）

from mvp_config import MvpConfig                            # noqa: E402
from wo3_config import Wo3Config                            # noqa: E402
from mvp_embedder import CharHashEmbedder                   # noqa: E402
from wo3_ir_query import QueryRewritePipeline, TTLRewriteCache  # noqa: E402
from wo3_ir_retrieve import HybridRetriever                 # noqa: E402
from wo3_ir_eval import HitJudge                            # noqa: E402
from a3_capability_probe import HttpJson                    # noqa: E402

DATA = ROOT / "test/data"
OUT = DATA / "s1_milvus_retest.json"
BASE = "http://127.0.0.1:19531"


class MilvusVectorStore:
    """真实 Milvus REST v2 向量库：隔离 collection 建库→分批灌库→ANN→自清理。

    参数: chunks: anchor 切块列表；dim: 向量维度（与产品嵌入器一致，默认 1024）。
    """
    NAME = "s1_ir_hnsw_1024"       # 本脚本自建专用名，不与 4 个 rag_* 冲突
    BATCH = 50                     # 1024 维向量 JSON 较大，分批插入避免超限

    def __init__(self, chunks: list, dim: int = MvpConfig.EMBED_DIM) -> None:
        self.chunks = chunks
        self.dim = dim
        self.http = HttpJson(BASE)
        self.embedder = CharHashEmbedder()
        self.steps = []

    def list_cols(self) -> list:
        """只读列出 default 库 collection（用于证明他人 collection 未被动过）。"""
        r = self.http.request("/v2/vectordb/collections/list", {"dbName": "default"})
        return r["body"].get("data", []) if isinstance(r["body"], dict) else []

    def build(self) -> dict:
        """建 HNSW/COSINE 索引并分批插入全部 anchor 向量，返回真实步骤证据。"""
        create = {"collectionName": self.NAME,
                  "schema": {"autoId": False, "enabledDynamicField": True, "fields": [
                      {"fieldName": "id", "dataType": "Int64", "isPrimary": True},
                      {"fieldName": "vec", "dataType": "FloatVector",
                       "elementTypeParams": {"dim": str(self.dim)}},
                      {"fieldName": "chunk_id", "dataType": "VarChar",
                       "elementTypeParams": {"max_length": "128"}}]},
                  "indexParams": [{"fieldName": "vec", "indexName": "vec_hnsw",
                                   "metricType": "COSINE", "indexType": "HNSW",
                                   "params": {"M": 16, "efConstruction": 200}}]}
        r = self.http.request("/v2/vectordb/collections/create", create)
        self.steps.append({"step": "create_hnsw", "http": r["http"],
                           "code": self._code(r)})
        if self._code(r) != 0:
            return {"ok": False, "steps": self.steps}
        vecs = [self.embedder.embed(c["text"]) for c in self.chunks]
        inserted = 0
        for i in range(0, len(vecs), self.BATCH):
            rows = [{"id": j, "vec": vecs[j],
                     "chunk_id": self.chunks[j]["chunk_id"]}
                    for j in range(i, min(i + self.BATCH, len(vecs)))]
            r = self.http.request("/v2/vectordb/entities/insert",
                                  {"collectionName": self.NAME, "data": rows})
            ok = self._code(r) == 0
            self.steps.append({"step": "insert_%d" % i, "http": r["http"],
                               "code": self._code(r), "rows": len(rows)})
            inserted += len(rows) if ok else 0
            if not ok:
                return {"ok": False, "steps": self.steps, "inserted": inserted}
        # warmup：轮询确认刚插入数据对 ANN 可见（Milvus growing segment 可见性）
        warm = self._warmup(vecs[0])
        return {"ok": warm["ok"], "steps": self.steps, "inserted": inserted,
                "warmup": warm, "dim": self.dim, "row_count": len(vecs)}

    def _warmup(self, vec: list) -> dict:
        """用首条向量自检索，最多等 10×1s，确认真实库数据可见。"""
        for i in range(10):
            hits = self.search_vec(vec, 1)
            if hits:
                return {"ok": True, "attempt": i + 1, "top_id": hits[0][0]}
            time.sleep(1)
        return {"ok": False, "attempt": 10}

    def search_vec(self, vec: list, top_k: int) -> list:
        """真实 ANN 检索，返回 [(主键 id, COSINE 距离)]，按距离降序。"""
        r = self.http.request("/v2/vectordb/entities/search", {
            "collectionName": self.NAME, "data": [vec], "annsField": "vec",
            "limit": top_k, "outputFields": ["id"],
            "searchParams": {"metricType": "COSINE", "params": {"ef": 64}}})
        body = r["body"]
        if not isinstance(body, dict) or self._code(r) != 0:
            return []
        return [(int(h["id"]), float(h.get("distance", 0.0)))
                for h in body.get("data", []) if "id" in h]

    def drop(self) -> dict:
        """仅删除本脚本自建的 collection，返回清理结果。"""
        r = self.http.request("/v2/vectordb/collections/drop",
                              {"collectionName": self.NAME})
        return {"http": r["http"], "code": self._code(r),
                "cleaned": self._code(r) == 0}

    @staticmethod
    def _code(r: dict) -> int:
        """取 Milvus 响应 code；非字典返回 -999。"""
        return r["body"].get("code", -999) if isinstance(r["body"], dict) else -999


class MilvusDenseIndex:
    """与产品 DenseIndex 同接口的真实 ANN 适配器（唯一被替换的变量）。

    参数: store: 真实 Milvus 向量库；chunks: 本地语料（按主键还原 payload）。
    说明: 向量检索真实发生在 Milvus；文档字段沿用产品 DenseIndex 的本地还原口径。
    """
    def __init__(self, store: MilvusVectorStore, chunks: list) -> None:
        self.store = store
        self.chunks = chunks
        self.embedder = CharHashEmbedder()
        self.latencies = []       # 每次 ANN 单路墙钟时延（含嵌入 + HTTP 往返）

    def search(self, query: str, top_k: int = Wo3Config.DENSE_TOP) -> list:
        """真实 ANN Top-K；返回与 DenseIndex.search 相同的 [{chunk, score}]。"""
        t0 = time.perf_counter()
        vec = self.embedder.embed(query)
        hits = self.store.search_vec(vec, top_k)
        self.latencies.append((time.perf_counter() - t0) * 1000)
        return [{"chunk": self.chunks[i], "score": round(d, 4)}
                for i, d in hits if 0 <= i < len(self.chunks)]


class RetestRunner:
    """单变量对照：同 golden / 同 chunks / 同改写，仅 dense 后端不同。

    参数: store: 真实 Milvus 向量库（proxy 组不使用，仅 milvus 组注入）。
    """
    def __init__(self, store: MilvusVectorStore) -> None:
        self.store = store
        self.golden = [json.loads(l) for l in
                       MvpConfig.GOLDEN_SET.read_text(encoding="utf-8").splitlines()
                       if l.strip()]
        chunks = json.loads(Wo3Config.KE_CHUNKS.read_text(encoding="utf-8"))
        self.chunks = [c for c in chunks if c["strategy"] == "anchor"]

    def _retriever(self, backend: str) -> HybridRetriever:
        """构造产品检索器；milvus 组仅替换 dense 属性，其余完全不动。"""
        r = HybridRetriever(self.chunks)
        if backend == "milvus":
            r.dense = MilvusDenseIndex(self.store, self.chunks)
        return r

    def run_one(self, backend: str) -> dict:
        """复刻 HybridEvaluator.evaluate 的双次 retrieve，保证 latency count=200
        与既有基线逐字可比；返回 hit@3、全链路时延、逐条明细、ANN 单路时延。
        """
        pipeline = QueryRewritePipeline(cache=TTLRewriteCache())
        retriever = self._retriever(backend)
        hits, details = 0, []
        for case in self.golden:
            q = case["query"]
            rw = pipeline.rewrite_sync([q], use_cache=True)[0]
            result = retriever.retrieve(rw["rewritten"])          # with-cache 组
            rn = pipeline.rewrite_sync([q], use_cache=False)[0]
            retriever.retrieve(rn["rewritten"])                    # no-cache 组
            hit = HitJudge.judge(case["ground_truth"], result["top"])
            hits += hit
            details.append({"query": q, "category": case["category"], "hit": hit,
                            "top": [x["chunk_id"] for x in result["top"]]})
        out = {"hit_at_3": round(hits / len(self.golden), 4), "hits": hits,
               "golden_size": len(self.golden),
               "latency": retriever.latency_stats(), "details": details}
        if backend == "milvus":
            s = sorted(retriever.dense.latencies)
            out["ann_latency_ms"] = {
                "p50": round(s[len(s) // 2], 3),
                "p95": round(s[min(int(len(s) * 0.95), len(s) - 1)], 3),
                "mean": round(sum(s) / len(s), 3), "count": len(s)}
        return out


class S1Report:
    """编排：建库 → 两组重测 → 自清理 → 与既有基线对照 → 落证据 JSON。"""
    def __init__(self) -> None:
        chunks = json.loads(Wo3Config.KE_CHUNKS.read_text(encoding="utf-8"))
        anchor = [c for c in chunks if c["strategy"] == "anchor"]
        self.store = MilvusVectorStore(anchor)
        self.runner = RetestRunner(self.store)

    def run(self) -> dict:
        """真实执行并落盘，返回证据字典。"""
        cols_before = self.store.list_cols()
        built = self.store.build()
        if not built["ok"]:
            self.store.drop()
            raise RuntimeError("Milvus 建库/灌库失败: " + json.dumps(built)[:300])
        try:
            proxy = self.runner.run_one("proxy")
            real = self.runner.run_one("milvus")
        finally:
            cleaned = self.store.drop()
        cols_after = self.store.list_cols()
        base = json.loads((DATA / "wo3_ir_result.json").read_text(encoding="utf-8"))
        changed = [{"query": p["query"], "proxy_hit": p["hit"],
                    "milvus_hit": r["hit"]}
                   for p, r in zip(proxy["details"], real["details"])
                   if p["hit"] != r["hit"]]
        report = {
            "schema": "s1.milvus_retest/v1",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scope": "S1：真实 Milvus HNSW 接入工单03 混合检索评测器，重测 Top-3 / 时延",
            "milvus": {"endpoint": BASE, "instance": "rag-milvus(milvusdb/milvus:v2.5.4)",
                       "collection": self.store.NAME, "index": "HNSW/COSINE M=16 efConstruction=200",
                       "dim": self.store.dim, "build": built, "cleanup": cleaned,
                       "others_before": cols_before, "others_after": cols_after},
            "proxy": proxy, "real_milvus": real,
            "baseline": {"ir_hybrid_hit_at_3": base["hybrid_hit_at_3"],
                         "ir_baseline_hit_at_3": base["baseline_hit_at_3"],
                         "ir_target": base["target"], "ir_latency": base["latency"]},
            "comparison": {
                "proxy_vs_baseline_hit_delta": round(
                    proxy["hit_at_3"] - base["hybrid_hit_at_3"], 4),
                "milvus_vs_baseline_hit_delta": round(
                    real["hit_at_3"] - base["hybrid_hit_at_3"], 4),
                "milvus_vs_proxy_hit_delta": round(
                    real["hit_at_3"] - proxy["hit_at_3"], 4),
                "cases_changed": changed, "changed_count": len(changed)},
            "verdict": "REAL_MILVUS_HNSW_RETEST_DONE",
            "boundaries": [
                "向量检索真实发生在 rag-milvus 健康实例；文档 payload 按主键从本地语料还原",
                "使用他人 rag-stack 项目实例，仅建隔离临时 collection 并测完 drop，他人 4 个 rag_* 零触碰",
                "唯一变量是 dense 后端（内存穷举余弦 → 真实 HNSW ANN）；改写/BM25/RRF/Rerank/命中判定沿用产品代码",
                "embedding 仍为 DETERMINISTIC_CHAR_HASH_1024 代理（非 bge 真实模型），本轮只换检索后端",
                "时延为单机本机回环实测，非生产集群/并发压测口径",
            ]}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report


class Cli:
    """命令行入口：真实执行并打印关键对照指标。"""
    @staticmethod
    def main(argv: list) -> int:
        r = S1Report().run()
        b, p, m = r["baseline"], r["proxy"], r["real_milvus"]
        print("VERDICT=", r["verdict"])
        print("MILVUS build rows=", r["milvus"]["build"]["row_count"],
              "cleaned=", r["milvus"]["cleanup"]["cleaned"],
              "others_before=", len(r["milvus"]["others_before"]),
              "others_after=", len(r["milvus"]["others_after"]))
        print("HIT@3 baseline=%.4f proxy=%.4f real_milvus=%.4f delta(m-b)=%+.4f"
              % (b["ir_hybrid_hit_at_3"], p["hit_at_3"], m["hit_at_3"],
                 r["comparison"]["milvus_vs_baseline_hit_delta"]))
        print("changed_cases=", r["comparison"]["changed_count"])
        print("LATENCY proxy=", p["latency"], " real_full=", m["latency"])
        print("ANN single-call(ms)=", m["ann_latency_ms"])
        return 0 if r["verdict"] == "REAL_MILVUS_HNSW_RETEST_DONE" else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
