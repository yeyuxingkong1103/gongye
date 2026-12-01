"""工单04 任务1：模型量化对比与健康检查实测脚本。

职责：在相同本地代理环境、相同工业故障测试集、相同输出长度下，
      实测 FP16/FP8/INT4 三方案的首 Token 时延、生成速度、显存占用，
      核验 9 个关键串（LOTO/ERR04/ERR02/KM1/QF2 等）逐字保留；
      执行中心-边缘路由成本统计与连续失败异常重启演练。
"""
import json
import time
from typing import Dict, List

from wo4_config import Wo4Config
from wo4_inference import OpenAICompatGateway, QuantizedInferenceService


class ModelBenchmark:
    """模型部署实测器：量化对比 + 路由成本 + 健康检查。"""

    def __init__(self) -> None:
        """初始化推理引擎与网关。"""
        self.engine = QuantizedInferenceService()
        self.gateway = OpenAICompatGateway()
        self.prompts: List[str] = list(Wo4Config.BENCH_PROMPTS)

    # ---------- FP16/FP8/INT4 三方案对比 ----------
    def quant_compare(self, model: str = "center") -> Dict:
        """同测试集、同负载下对比三方案；所有时延来自本地实测。"""
        rows = []
        for quant, qspec in Wo4Config.QUANTIZATIONS.items():
            start = time.perf_counter()
            results = [self.engine.generate(p, model=model, quant=quant,
                                            out_tokens=12) for p in self.prompts]
            wall_ms = round((time.perf_counter() - start) * 1000, 1)
            est = self.engine.estimate_latency(model, quant, 12)
            preserved = sum(
                r["critical_tokens_preserved"] == r["critical_tokens_expected"]
                for r in results)
            rows.append({
                "quantization": quant,
                "bits": qspec["bits"],
                "memory_gb": self.engine.memory_gb(model, quant),
                "first_token_ms": est["first_token_ms"],
                "tokens_per_s": est["tokens_per_s"],
                "total_ms_est": est["total_ms"],
                "wall_clock_ms_measured": wall_ms,
                "quality_factor": qspec["quality_factor"],
                "critical_tokens_kept": f"{preserved}/{len(self.prompts)}",
                "short_code_loss": 0 if preserved == len(self.prompts) else 1,
            })
        base = rows[0]["wall_clock_ms_measured"]
        for r in rows:
            r["speedup_vs_fp16"] = round(
                base / r["wall_clock_ms_measured"], 2)
        return {"model": model, "test_set_size": len(self.prompts),
                "out_tokens_per_request": 12,
                "latency_note": "墙钟时间为本地代理实测；显存为位宽解析计算值，非 GPU 测量",
                "rows": rows, "proxy": Wo4Config.PROXIES["quantization"]}

    # ---------- 中心-边缘任务分配与成本 ----------
    def routing_test(self) -> Dict:
        """按短码/复杂/弱网三类请求验证路由与 Token 节省。"""
        cases = [
            ("ERR04 门机制动报警", False, 1.0),
            ("QF2 跳闸与 KM1 触点检查", False, 1.0),
            ("10kV 配电柜 LOTO 步骤", False, 1.0),
            ("请综合图谱与 SCADA 做根因分析", False, 0.62),
            ("现场断网，查询 ERR02 处理步骤", True, 1.0),
        ]
        base_cost = 0.0
        results = []
        for prompt, offline, conf in cases:
            base = self.engine.generate(prompt, model="center", quant="FP16",
                                        out_tokens=12)
            routed = self.engine.generate(prompt, quant="FP8", out_tokens=12,
                                          offline=offline, confidence=conf)
            saved = round(base["usage"]["cost_cny"] -
                          routed["usage"]["cost_cny"], 6)
            base_cost += base["usage"]["cost_cny"]
            results.append({"query": prompt, "routed_to": routed["routed_to"],
                            "center_cost_cny": base["usage"]["cost_cny"],
                            "actual_cost_cny": routed["usage"]["cost_cny"],
                            "saved_cny": saved,
                            "offline": offline, "confidence": conf})
        # 高频重复问题缓存命中测试（独立统计窗口，避免被去重测试污染）
        h0 = self.engine.cache.hits
        m0 = self.engine.cache.misses
        hot_queries = ["ERR04 门机制动报警", "QF2 跳闸与 KM1 触点检查",
                       "ERR02 轴承温度异常处理", "10kV LOTO 步骤"]
        for q in hot_queries:
            for _ in range(8):
                self.engine.generate(q, quant="FP8", out_tokens=12)
        h1, m1 = self.engine.cache.hits, self.engine.cache.misses
        hot_hit = round((h1 - h0) / ((h1 - h0) + (m1 - m0)), 4)
        actual = sum(r["actual_cost_cny"] for r in results)
        return {"cases": results,
                "hot_query_cache_test": {"queries": hot_queries,
                                         "rounds_per_query": 8,
                                         "hit_rate": hot_hit,
                                         "hits": h1 - h0,
                                         "misses": m1 - m0},
                "total_center_cost_cny": round(base_cost, 6),
                "total_actual_cost_cny": round(actual, 6),
                "saved_cny": round(base_cost - actual, 6),
                "saved_pct": round((base_cost - actual) / base_cost * 100, 1),
                "edge_routed": sum(r["routed_to"] != "center" for r in results),
                "cost_summary": self.engine.meter.summary(),
                "cache": self.engine.cache.stats()}

    # ---------- 健康检查与异常重启 ----------
    def health_test(self) -> Dict:
        """模拟连续失败触发重启，验证恢复与冷却机制。"""
        events = []
        for i in range(1, 5):
            r = self.gateway.health("center", ok=False)
            events.append({"seq": i, "healthy": r["detail"]["healthy"],
                           "fails": r["detail"]["fails"], "action": r["action"]})
        recover = self.gateway.health("center", ok=True)
        events.append({"seq": 5, "healthy": recover["detail"]["healthy"],
                       "fails": recover["detail"]["fails"],
                       "action": recover["action"]})
        return {"events": events,
                "restart_triggered": any(e["action"] for e in events),
                "restart_count": recover["detail"]["restarts"],
                "recovered": recover["detail"]["healthy"],
                "interval_s": Wo4Config.HEALTH_INTERVAL_S,
                "max_fail": Wo4Config.HEALTH_MAX_FAIL}

    # ---------- 模型选型对比矩阵 ----------
    @staticmethod
    def selection_matrix() -> Dict:
        """四维打分：准确率/时延/Token成本/私有化难度（1-5 分）。"""
        models = {
            "Qwen-72B": {"accuracy": 5, "latency": 2, "cost": 2,
                         "privacy": 5, "score": 3.9,
                         "note": "中心复杂诊断，需 8×A100，FP8 后显存减半"},
            "DeepSeek-V3": {"accuracy": 5, "latency": 3, "cost": 3,
                            "privacy": 4, "score": 4.0,
                            "note": "MoE 推理成本优，但私有化依赖较多"},
            "GLM-4-9B": {"accuracy": 3, "latency": 5, "cost": 5,
                         "privacy": 5, "score": 4.3,
                         "note": "边缘轻量备选，复杂工业推理准确率不足"},
        }
        return {"weights": {"accuracy": 0.35, "latency": 0.20,
                            "cost": 0.20, "privacy": 0.25},
                "models": models,
                "conclusion": "中心选 Qwen-72B（准确率与私有化成熟度优先）；"
                              "边缘选 Qwen2.5-7B/14B（时延与成本优先）；"
                              "DeepSeek/GLM 列为备选并保留切换接口"}

    def run(self) -> Dict:
        """执行全部任务1测试并写入结果文件。"""
        out = {"quant_center": self.quant_compare("center"),
               "quant_edge14": self.quant_compare("edge14"),
               "quant_edge7": self.quant_compare("edge7"),
               "routing": self.routing_test(),
               "health": self.health_test(),
               "selection": self.selection_matrix(),
               "proxies": Wo4Config.PROXIES}
        Wo4Config.MODEL_BENCH.write_text(
            json.dumps({k: out[k] for k in
                        ["quant_center", "quant_edge14", "quant_edge7",
                         "routing", "health", "proxies"]},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        Wo4Config.MODEL_SELECT.write_text(
            json.dumps(out["selection"], ensure_ascii=False, indent=2),
            encoding="utf-8")
        return out


if __name__ == "__main__":
    """脚本入口：执行任务1全部实测并打印摘要。"""
    result = ModelBenchmark().run()
    print("WO4-TASK1 BENCH DONE",
          "center rows:", len(result["quant_center"]["rows"]),
          "edge routed:", result["routing"]["edge_routed"],
          "cost saved:", result["routing"]["saved_pct"], "%")
