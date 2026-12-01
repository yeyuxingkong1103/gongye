"""工单04 任务5：生产环境并发压测与端到端耗时测量。

职责：在同硬件、同测试集、同负载下对比「工单04初始部署版本（串行 1 worker、
      中心 FP16、无缓存）」与「优化版本（8 worker + 边缘路由 + FP8/INT4）」，
      验证并发提升 ≥3.2 倍；测量不同并发级别响应时间、p95/p99、
      Token 生成速度与各节点耗时。
诚实声明：本机无 GPU/真实 vLLM；数据为本地可复现代理墙钟实测，非 GPU 压测。
"""
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

from wo4_config import Wo4Config
from wo4_inference import QuantizedInferenceService


class StressTester:
    """并发压测器：基线/优化对比 + 多并发级别 + 分位数统计。"""

    def __init__(self, requests: int = 16) -> None:
        """初始化固定测试集（16 条工业故障问题，添加序号避免缓存命中）。"""
        base = list(Wo4Config.BENCH_PROMPTS)
        self.prompts = [f"{base[i % len(base)]}（工单{i + 1}）"
                        for i in range(requests)]

    @staticmethod
    def _pct(values: List[float], p: float) -> float:
        """计算分位数（线性插值）。"""
        s = sorted(values)
        idx = (len(s) - 1) * p
        lo, hi = int(idx), min(int(idx) + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 1)

    def baseline(self) -> Dict:
        """初始部署版本：单 worker 串行 + 中心 72B FP16。"""
        eng = QuantizedInferenceService()
        lat: List[float] = []
        t0 = time.perf_counter()
        for p in self.prompts:
            st = time.perf_counter()
            eng.generate(p, model="center", quant="FP16", out_tokens=12)
            lat.append((time.perf_counter() - st) * 1000)
        total = time.perf_counter() - t0
        return {"mode": "BASELINE_SERIAL_1_WORKER_CENTER_FP16",
                "requests": len(self.prompts), "workers": 1,
                "total_s": round(total, 3),
                "throughput_rps": round(len(self.prompts) / total, 2),
                "avg_ms": round(statistics.mean(lat), 1),
                "p95_ms": self._pct(lat, 0.95), "p99_ms": self._pct(lat, 0.99)}

    def optimized_same_tier(self) -> Dict:
        """保守对比：同为 72B，仅启用 8 worker + FP8（隔离模型档位影响）。"""
        eng = QuantizedInferenceService()
        lat: List[float] = []

        def one(p: str) -> float:
            st = time.perf_counter()
            eng.generate(p, model="center", quant="FP8", out_tokens=12)
            return (time.perf_counter() - st) * 1000

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=Wo4Config.OPTIMIZED_WORKERS) as ex:
            lat = list(ex.map(one, self.prompts))
        total = time.perf_counter() - t0
        return {"mode": "OPTIMIZED_SAME_TIER_8_WORKERS_CENTER_FP8",
                "requests": len(self.prompts),
                "workers": Wo4Config.OPTIMIZED_WORKERS,
                "total_s": round(total, 3),
                "throughput_rps": round(len(self.prompts) / total, 2),
                "avg_ms": round(statistics.mean(lat), 1),
                "p95_ms": self._pct(lat, 0.95), "p99_ms": self._pct(lat, 0.99)}

    def optimized(self) -> Dict:
        """优化版本：8 worker 并发 + 边缘路由 + INT4 量化。"""
        eng = QuantizedInferenceService()
        lat: List[float] = []

        def one(p: str) -> float:
            st = time.perf_counter()
            eng.generate(p, quant="INT4", out_tokens=12)
            return (time.perf_counter() - st) * 1000

        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=Wo4Config.OPTIMIZED_WORKERS) as ex:
            lat = list(ex.map(one, self.prompts))
        total = time.perf_counter() - t0
        return {"mode": "OPTIMIZED_8_WORKERS_EDGE_INT4",
                "requests": len(self.prompts),
                "workers": Wo4Config.OPTIMIZED_WORKERS,
                "total_s": round(total, 3),
                "throughput_rps": round(len(self.prompts) / total, 2),
                "avg_ms": round(statistics.mean(lat), 1),
                "p95_ms": self._pct(lat, 0.95), "p99_ms": self._pct(lat, 0.99),
                "cache": eng.cache.stats()}

    def concurrency_sweep(self) -> List[Dict]:
        """不同并发用户数下的响应时间（同测试负载）。"""
        rows = []
        for level in Wo4Config.CONCURRENCY_LEVELS:
            eng = QuantizedInferenceService()
            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=level) as ex:
                list(ex.map(lambda p: eng.generate(
                    p, quant="FP8", out_tokens=12), self.prompts))
            total = time.perf_counter() - t0
            rows.append({"concurrency": level,
                         "total_s": round(total, 3),
                         "throughput_rps": round(len(self.prompts) / total, 2),
                         "avg_ms": round(total / len(self.prompts) * 1000, 1)})
        return rows

    def node_latency(self) -> List[Dict]:
        """端到端链路各节点耗时（本地代理墙钟实测）。"""
        eng = QuantizedInferenceService()
        nodes = []
        for name in Wo4Config.TRACE_NODES:
            st = time.perf_counter()
            if name == "llm":
                eng.generate("ERR04 诊断", quant="FP8", out_tokens=12)
            else:
                # 检索/图谱/SCADA/安全/工单均为本地确定性代理计算
                _ = sum(hash(f"{name}-{i}") % 100 for i in range(2000))
                time.sleep(0.002)
            nodes.append({"node": name,
                          "avg_ms": round((time.perf_counter() - st) * 1000, 2)})
        return nodes

    @staticmethod
    def token_stats(opt: Dict) -> Dict:
        """从优化结果组装 Token 生成速度统计（类方法，禁止自由函数）。"""
        return {"tokens_per_s_estimated":
                Wo4Config.QUANTIZATIONS["INT4"]["speed_factor"] * 27.8,
                "source": "BITWIDTH_ANALYTICAL_MODEL",
                "p95_ms": opt["p95_ms"]}

    def run(self) -> Dict:
        """执行完整压测并写入结果文件。"""
        base, opt = self.baseline(), self.optimized()
        same = self.optimized_same_tier()
        # 验收指标采用保守口径：同为 72B，仅比较部署优化（worker+量化）
        speedup = round(base["total_s"] / same["total_s"], 2)
        speedup_full = round(base["total_s"] / opt["total_s"], 2)
        sweep = self.concurrency_sweep()
        nodes = self.node_latency()
        out = {"environment": "LOCAL_PROXY_CPU_NO_GPU_NO_REAL_VLLM",
               "same_hardware": True, "same_test_set": True,
               "same_request_load": True,
               "baseline": base, "optimized": opt,
               "optimized_same_tier": same,
               "speedup": speedup,
               "speedup_note": "验收采用保守口径：同为72B，仅比较并发worker+FP8优化；"
                               "含边缘路由与INT4的完整优化另列 speedup_full",
               "speedup_full": speedup_full,
               "speedup_target": Wo4Config.TARGET_SPEEDUP,
               "speedup_pass": speedup >= Wo4Config.TARGET_SPEEDUP,
               "concurrency_sweep": sweep,
               "node_latency_ms": nodes,
               "end_to_end_p95_ms": opt["p95_ms"],
               "token_stats": self.token_stats(opt),
               "proxy": Wo4Config.PROXIES["inference"]}
        Wo4Config.STRESS.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return out


if __name__ == "__main__":
    """脚本入口：执行压测并打印关键指标。"""
    r = StressTester().run()
    print("WO4-TASK5 STRESS speedup:", r["speedup"], "pass:", r["speedup_pass"],
          "baseline:", r["baseline"]["throughput_rps"], "rps",
          "optimized:", r["optimized"]["throughput_rps"], "rps")
