"""工单8（04）—— 模型选型、vLLM 部署配置与中心-边缘路由。

建立模型选型对比矩阵（准确率/时延/成本/私有化难度），生成 vLLM 启动
配置与 FP16/FP8/INT4 量化方案；实现中心 72B / 边缘 7B/14B 任务分配与
Token 成本计量。真实推理性能须在 GPU 上运行 run_vllm 后回填，禁止编造。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.storage import CacheStore   # noqa: E402

# 模型选型矩阵（1-10 分，私有化难度分数越高越易私有化）
MODEL_MATRIX: Dict[str, dict] = {
    "Qwen2.5-72B": {"tier": "center", "accuracy": 9, "latency": 4, "cost": 3, "private": 6, "params_b": 72},
    "DeepSeek-V3": {"tier": "center", "accuracy": 9, "latency": 6, "cost": 5, "private": 8, "params_b": 67},
    "GLM-4": {"tier": "center", "accuracy": 8, "latency": 6, "cost": 6, "private": 7, "params_b": 9},
    "Qwen2.5-14B": {"tier": "edge", "accuracy": 8, "latency": 8, "cost": 8, "private": 8, "params_b": 14},
    "Qwen2.5-7B": {"tier": "edge", "accuracy": 7, "latency": 9, "cost": 9, "private": 9, "params_b": 7},
}

# 量化方案：每参数字节数、相对 FP16 的速度系数、显存系数
QUANT_SCHEMES: Dict[str, dict] = {
    "FP16": {"bytes": 2.0, "speed": 1.0, "desc": "基线精度"},
    "FP8": {"bytes": 1.0, "speed": 1.6, "desc": "近无损加速"},
    "INT4": {"bytes": 0.5, "speed": 2.2, "desc": "高压缩，需校验短码/安全"},
}

WEIGHTS = {"accuracy": 0.4, "latency": 0.2, "cost": 0.2, "private": 0.2}


@dataclass
class RouteDecision:
    """一次路由决策。"""
    model: str
    tier: str
    reason: str
    prompt_tokens: int = 0
    cost_yuan: float = 0.0
    cache_hit: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class ModelRouter:
    """模型选型 + 中心/边缘路由 + 成本计量 + 缓存。"""

    def __init__(self, cache: CacheStore | None = None) -> None:
        self.cache = cache or CacheStore()
        self.usage: Dict[str, dict] = {}

    def rank_models(self, tier: str | None = None) -> List[dict]:
        """按加权评分排序模型选型矩阵。"""
        rows = []
        for name, m in MODEL_MATRIX.items():
            if tier and m["tier"] != tier:
                continue
            score = sum(m[k] * w for k, w in WEIGHTS.items())
            rows.append({"model": name, "tier": m["tier"], "score": round(score, 2), **m})
        return sorted(rows, key=lambda x: x["score"], reverse=True)

    def select(self, tier: str | None = None) -> str:
        """选择最优模型。"""
        return self.rank_models(tier)[0]["model"]

    @staticmethod
    def vram_gb(params_b: float, quant: str) -> float:
        """显存估算：参数量 × 每参数字节数（不含 KV cache 余量）。"""
        return round(params_b * QUANT_SCHEMES[quant]["bytes"], 1)

    @staticmethod
    def vllm_launch_cmd(model_path: str, quant: str, port: int = 8000) -> str:
        """生成 vLLM 启动命令（OpenAI 兼容）。"""
        extra = {"FP16": "", "FP8": "--quantization fp8 ",
                 "INT4": "--quantization awq "}[quant]
        return (f"python -m vllm.entrypoints.openai.api_server "
                f"--model {model_path} {extra}--tensor-parallel-size 4 "
                f"--max-model-len 8192 --gpu-memory-utilization 0.90 --port {port}")

    def route(self, query: str, complexity: float) -> RouteDecision:
        """中心/边缘任务分配：低复杂度短问题走边缘 7B，复杂问题走中心 72B。"""
        key = self.cache.make_key(query, "route")
        cached = self.cache.get(key)
        if cached is not None:
            cached.cache_hit = True
            self._account(cached.model, cached.prompt_tokens, cached.cost_yuan)
            return cached
        tokens = len(query)
        if complexity < 0.4 and tokens < 60:
            model, tier, reason = "Qwen2.5-7B", "edge", "低复杂度短问走边缘，降本"
        elif complexity < 0.7:
            model, tier, reason = "Qwen2.5-14B", "edge", "中等复杂度走边缘 14B"
        else:
            model, tier, reason = "Qwen2.5-72B", "center", "复杂诊断走中心 72B"
        # 示例单价（元/千 token）：中心 0.05，边缘 0.008
        price = 0.05 if tier == "center" else 0.008
        cost = round(tokens / 1000 * price, 6)
        decision = RouteDecision(model=model, tier=tier, reason=reason,
                                 prompt_tokens=tokens, cost_yuan=cost)
        self.cache.set(key, decision, ttl=600)
        self._account(model, tokens, cost)
        return decision

    def _account(self, model: str, tokens: int, cost: float) -> None:
        u = self.usage.setdefault(model, {"calls": 0, "tokens": 0, "cost_yuan": 0.0})
        u["calls"] += 1
        u["tokens"] += tokens
        u["cost_yuan"] = round(u["cost_yuan"] + cost, 6)

    def cost_report(self) -> Dict:
        """中心/边缘分别计量成本。"""
        total = round(sum(u["cost_yuan"] for u in self.usage.values()), 6)
        return {"by_model": self.usage, "total_cost_yuan": total,
                "cache": self.cache.stats()}

    def edge_saving(self) -> float:
        """边缘路由相对全部走中心的成本节省比例。"""
        edge_cost = sum(u["cost_yuan"] for m, u in self.usage.items()
                        if MODEL_MATRIX.get(m, {}).get("tier") == "edge")
        total = sum(u["cost_yuan"] for u in self.usage.values()) or 1e-9
        return round(edge_cost / total, 4)


if __name__ == "__main__":
    r = ModelRouter()
    print("中心选型:", [x["model"] for x in r.rank_models("center")])
    print("边缘选型:", [x["model"] for x in r.rank_models("edge")])
    print("72B INT4 显存估算(GB):", r.vram_gb(72, "INT4"))
    print("vLLM 命令:", r.vllm_launch_cmd("/models/Qwen2.5-72B", "FP8"))
    for q, c in [("轴承温度高", 0.2), ("主起升变频器ERR04复杂排查", 0.85)]:
        print(r.route(q, c).to_dict())
    print(r.cost_report())
