"""S1 时延公平对照（独立复跑）：隔离 dense 检索后端本身耗时。

动机：s1_milvus_retest.py 里 proxy 组先跑、milvus 组后跑，全链路时延含
      asyncio/BM25/Rerank 与冷热顺序偏差，不足以单独判定「检索后端谁快」。
做法：同一批 100 条改写后 query，ABBA 交替顺序多轮，分别直接调用
      DenseIndex.search（内存穷举）与 MilvusDenseIndex.search（真实 HNSW ANN），
      单线程顺序计时，消除调度与顺序偏差；含一轮预热不计入统计。
输出: test/data/s1_latency_bench.json    用法: python s1_latency_bench.py
"""
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "coding"))
sys.path.insert(0, str(HERE))

from mvp_config import MvpConfig                            # noqa: E402
from wo3_config import Wo3Config                            # noqa: E402
from wo3_ir_query import QueryRewritePipeline               # noqa: E402
from wo3_ir_retrieve import DenseIndex                      # noqa: E402
from s1_milvus_retest import MilvusVectorStore, MilvusDenseIndex  # noqa: E402

DATA = ROOT / "test/data"
OUT = DATA / "s1_latency_bench.json"


class DenseLatencyBench:
    """dense-only 公平计时：多轮交替、预热剔除、两种后端共用同一批 query。

    参数: chunks: anchor 语料；rounds: 交替轮数（每轮两种后端各测一遍全量）。
    """
    ROUNDS = 5

    def __init__(self, chunks: list, rounds: int = ROUNDS) -> None:
        self.chunks = chunks
        self.rounds = rounds
        self.golden = [json.loads(l) for l in
                       MvpConfig.GOLDEN_SET.read_text(encoding="utf-8").splitlines()
                       if l.strip()]
        pipeline = QueryRewritePipeline()
        self.queries = [pipeline.rewrite_sync([g["query"]])[0]["rewritten"]
                        for g in self.golden]

    @staticmethod
    def _measure(backend, queries: list) -> list:
        """顺序逐条调用 backend.search，返回每次墙钟毫秒数（含嵌入，不含其他链路）。"""
        samples = []
        for q in queries:
            t0 = time.perf_counter()
            backend.search(q)
            samples.append((time.perf_counter() - t0) * 1000)
        return samples

    @staticmethod
    def _stat(samples: list) -> dict:
        """返回 p50 / p95 / mean / min / max / count（毫秒，保留 3 位）。"""
        s = sorted(samples)
        return {"p50_ms": round(statistics.median(s), 3),
                "p95_ms": round(s[min(int(len(s) * 0.95), len(s) - 1)], 3),
                "mean_ms": round(sum(s) / len(s), 3),
                "min_ms": round(s[0], 3), "max_ms": round(s[-1], 3),
                "count": len(s)}

    def run(self) -> dict:
        """真实建库 → 预热 → ABBA 交替多轮 → 自清理 → 汇总落盘。"""
        store = MilvusVectorStore(self.chunks)
        built = store.build()
        if not built["ok"]:
            store.drop()
            raise RuntimeError("建库失败: " + json.dumps(built)[:300])
        proxy, real = DenseIndex(self.chunks), MilvusDenseIndex(store, self.chunks)
        warm, samples_p, samples_m, rounds = {}, [], [], []
        try:
            # 预热一轮（两种后端各一次全量），不计入统计
            self._measure(proxy, self.queries)
            self._measure(real, self.queries)
            warm = {"warmup_queries": len(self.queries), "excluded": True}
            for k in range(self.rounds):
                order = (("proxy", "milvus") if k % 2 == 0
                         else ("milvus", "proxy"))   # ABBA 消除顺序偏差
                for name in order:
                    backend = proxy if name == "proxy" else real
                    ms = self._measure(backend, self.queries)
                    (samples_p if name == "proxy" else samples_m).extend(ms)
                    rounds.append({"round": k + 1, "backend": name,
                                   "p50_ms": self._stat(ms)["p50_ms"]})
        finally:
            cleaned = store.drop()
        p, m = self._stat(samples_p), self._stat(samples_m)
        report = {
            "schema": "s1.latency_bench/v1",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scope": "S1 补充：dense 检索后端时延公平对照（ABBA 交替 5 轮）",
            "method": {"queries": len(self.queries), "rounds": self.rounds,
                       "samples_per_backend": len(samples_p),
                       "warmup": warm, "order": "ABBA 交替，单线程顺序计时",
                       "included": "嵌入 + 检索后端本身；不含 asyncio/BM25/RRF/Rerank"},
            "proxy_mem_exhaustive": p, "real_milvus_hnsw_ann": m,
            "comparison": {"p50_ratio_real_over_proxy": round(m["p50_ms"] / p["p50_ms"], 4),
                           "p50_delta_ms": round(m["p50_ms"] - p["p50_ms"], 3)},
            "rounds_detail": rounds, "cleanup": cleaned,
            "note": "真实 Milvus 为 C++ HNSW + HTTP 回环；内存穷举为纯 Python 228×1024 点积"}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report


class Cli:
    """入口：真实执行并打印两后端时延统计。"""
    @staticmethod
    def main(argv: list) -> int:
        chunks = json.loads(Wo3Config.KE_CHUNKS.read_text(encoding="utf-8"))
        anchor = [c for c in chunks if c["strategy"] == "anchor"]
        r = DenseLatencyBench(anchor).run()
        print("ROUNDS=", r["method"]["rounds"], "samples=", r["method"]["samples_per_backend"],
              "cleaned=", r["cleanup"]["cleaned"])
        print("PROXY(mem exhaustive) =", r["proxy_mem_exhaustive"])
        print("REAL (Milvus HNSW ANN)=", r["real_milvus_hnsw_ann"])
        print("p50 ratio real/proxy =", r["comparison"]["p50_ratio_real_over_proxy"])
        return 0 if r["cleanup"]["cleaned"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
