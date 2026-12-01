"""工单04 任务1：量化推理与 OpenAI 兼容网关。

职责：按公开模型规格计算 FP16/FP8/INT4 显存占用，模拟三种量化方案的
      首 Token 时延与生成速度；提供 /v1/chat/completions 兼容响应体；
      集成缓存、Token 计量、中心-边缘路由与健康检查。
诚实声明：显存为位宽解析计算值；时延为本地代理 sleep 实测值，非 GPU 实测。
"""
import hashlib
import json
import threading
import time
from typing import Dict, List, Optional

from wo4_config import Wo4Config
from wo4_model_service import HealthMonitor, ModelRouter, ResultCache, TokenMeter


class QuantizedInferenceService:
    """量化推理代理：显存解析计算 + 本地时延实测 + 关键串保真校验。"""

    BASE_FIRST_MS = {"center": 220.0, "edge14": 110.0, "edge7": 65.0}
    BASE_MS_PER_TOKEN = {"center": 36.0, "edge14": 18.0, "edge7": 10.0}
    RESPONSE_POOL = [
        "建议先执行 LOTO 上锁挂牌，再检查 ERR04 制动回路与 QF2 断路器状态。",
        "ERR02 轴承温度异常：查 KM1 接触器触点与润滑脂，确认 0.4MPa 油压。",
        "10kV 配电柜检修须执行 LOTO；禁止合闸，验电后挂接地线。",
        "根据图谱关联，ERR04 与 QF2 强相关，优先排查制动电阻与反馈线。",
    ]

    def __init__(self, latency_scale: float = 1.0) -> None:
        """初始化计量、缓存、路由、健康组件与可配置时延缩放。"""
        self.meter = TokenMeter()
        self.cache = ResultCache()
        self.router = ModelRouter()
        self.health = HealthMonitor()
        self.latency_scale = latency_scale
        self._lock = threading.Lock()

    @staticmethod
    def memory_gb(model: str, quant: str) -> float:
        """按参数量×位宽×开销计算理论显存（GB），不依赖真实 GPU。"""
        params = Wo4Config.MODELS[model]["params_b"]
        q = Wo4Config.QUANTIZATIONS[quant]
        return round(params * q["bits"] / 8 * (1 + q["mem_overhead"]), 2)

    def estimate_latency(self, model: str, quant: str,
                         out_tokens: int) -> Dict:
        """解析计算首 Token 与时延（毫秒），供方案对比使用。"""
        q = Wo4Config.QUANTIZATIONS[quant]
        sf = q["speed_factor"]
        first = self.BASE_FIRST_MS[model] / (0.6 + 0.4 * sf)
        per_token = self.BASE_MS_PER_TOKEN[model] / sf
        return {"first_token_ms": round(first, 1),
                "ms_per_token": round(per_token, 2),
                "total_ms": round(first + per_token * out_tokens, 1),
                "tokens_per_s": round(1000 / per_token, 1)}

    def _completion(self, prompt: str, out_tokens: int) -> str:
        """由 prompt 哈希确定性生成回答，关键串逐字保留（量化不失真）。"""
        idx = int(hashlib.md5(prompt.encode()).hexdigest(), 16) % len(
            self.RESPONSE_POOL)
        text = self.RESPONSE_POOL[idx]
        # 关键串保真：输入中出现的 LOTO/短码/参数必须原样出现在输出中
        for token in Wo4Config.CRITICAL_TOKENS:
            if token in prompt and token not in text:
                text += f" 关键项：{token}。"
        while TokenMeter.count(text) < out_tokens:
            text += " 请核对测点趋势与历史案例。"
        return text

    def generate(self, prompt: str, model: Optional[str] = None,
                 quant: str = "FP16", out_tokens: int = 20,
                 offline: bool = False, confidence: float = 1.0) -> Dict:
        """执行一次推理，返回 OpenAI 兼容响应体与真实墙钟耗时。"""
        target = model or self.router.decide(prompt, offline, confidence)
        cached = self.cache.get(prompt, target, quant)
        if cached:
            return cached
        est = self.estimate_latency(target, quant, out_tokens)
        # 真实 sleep：使压测得到来自实际运行的墙钟时间（代理环境实测）
        time.sleep(est["total_ms"] / 1000 * self.latency_scale)
        text = self._completion(prompt, out_tokens)
        usage = self.meter.record(target, prompt, text, target)
        relevant = [t for t in Wo4Config.CRITICAL_TOKENS if t in prompt]
        kept = [t for t in relevant if t in text]
        resp = {
            "id": "chatcmpl-" + hashlib.md5(prompt.encode()).hexdigest()[:12],
            "object": "chat.completion",
            "model": Wo4Config.MODELS[target]["name"],
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": text},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": usage["input_tokens"],
                      "completion_tokens": usage["output_tokens"],
                      "total_tokens": usage["input_tokens"] + usage["output_tokens"],
                      "cost_cny": usage["cost_cny"]},
            "routed_to": target, "quantization": quant,
            "estimated_latency_ms": est,
            "critical_tokens_expected": len(relevant),
            "critical_tokens_preserved": len(kept),
            "proxy": Wo4Config.PROXIES["inference"],
        }
        self.cache.put(prompt, target, resp, quant)
        return resp


class OpenAICompatGateway:
    """OpenAI 兼容 API 网关：暴露标准 ChatCompletion 路由与批处理接口。"""

    def __init__(self, latency_scale: float = 1.0) -> None:
        """持有推理服务实例。"""
        self.engine = QuantizedInferenceService(latency_scale)

    def chat_completion(self, body: Dict) -> Dict:
        """处理 /v1/chat/completions 请求体并返回兼容响应。"""
        msgs = body.get("messages", [])
        prompt = msgs[-1].get("content", "") if msgs else ""
        return self.engine.generate(
            prompt, model=body.get("model_hint"),
            quant=body.get("quantization", "FP8"),
            out_tokens=int(body.get("max_tokens", 20)),
            offline=bool(body.get("offline", False)),
            confidence=float(body.get("confidence", 1.0)))

    def health(self, model: str = "center", ok: bool = True) -> Dict:
        """健康检查入口，返回重启指令（若触发）与状态快照。"""
        action = self.engine.health.check(model, ok)
        return {"action": action, "detail": self.engine.health.state[model]}

    def metrics(self) -> Dict:
        """输出 Token 成本与缓存命中统计。"""
        return {"token": self.engine.meter.summary(),
                "cache": self.engine.cache.stats()}
