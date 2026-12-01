"""工单04 任务1：本地私有化推理服务（OpenAI 兼容协议代理）。

职责：实现中心 72B / 边缘 7B/14B 模型注册、FP16/FP8/INT4 量化规格计算、
      OpenAI 兼容 ChatCompletion 接口、Token 成本计量、TTL 结果缓存、
      中心-边缘任务路由以及健康检查/异常重启决策。
说明：本机无 GPU / vLLM / Qwen 权重；推理时延为本地可复现代理实测，
      所有结果必须标注 VLLM_OPENAI_API_PROXY_NO_REAL_GPU_OR_QWEN_WEIGHTS。
"""
import hashlib
import json
import re
import threading
import time
from typing import Dict, List, Optional

from wo4_config import Wo4Config


class TokenMeter:
    """Token 计量器：按模型分别统计输入/输出 Token 与成本（人民币）。"""

    # 私有化摊薄成本（元/千 Token），取自中心 8×A100 / 边缘 1×L4 的估算
    PRICE = {"center": (0.012, 0.008), "edge14": (0.0030, 0.0020),
             "edge7": (0.0010, 0.0007)}

    def __init__(self) -> None:
        """初始化线程安全的计量表。"""
        self._lock = threading.Lock()
        self.records: List[Dict] = []

    @staticmethod
    def count(text: str) -> int:
        """估算 Token 数：中文按字计，英文按 4 字符/Token 计。"""
        cn = len(re.findall(r"[\u4e00-\u9fff]", text))
        other = len(re.sub(r"[\u4e00-\u9fff]", "", text))
        return cn + max(1, other // 4)

    def record(self, model: str, prompt: str, completion: str,
               routed_to: str) -> Dict:
        """记录一次请求并计算成本，返回计量明细。"""
        inp, out = self.count(prompt), self.count(completion)
        pin, pout = self.PRICE.get(model, self.PRICE["edge7"])
        cost = round(inp / 1000 * pin + out / 1000 * pout, 6)
        rec = {"model": model, "input_tokens": inp, "output_tokens": out,
               "cost_cny": cost, "routed_to": routed_to,
               "ts": round(time.time(), 3)}
        with self._lock:
            self.records.append(rec)
        return rec

    def summary(self) -> Dict:
        """汇总总 Token、总成本与按模型分布。"""
        with self._lock:
            recs = list(self.records)
        by_model: Dict[str, Dict] = {}
        for r in recs:
            m = by_model.setdefault(r["routed_to"],
                                    {"requests": 0, "tokens": 0, "cost_cny": 0.0})
            m["requests"] += 1
            m["tokens"] += r["input_tokens"] + r["output_tokens"]
            m["cost_cny"] = round(m["cost_cny"] + r["cost_cny"], 6)
        return {"total_requests": len(recs),
                "total_tokens": sum(r["input_tokens"] + r["output_tokens"]
                                    for r in recs),
                "total_cost_cny": round(sum(r["cost_cny"] for r in recs), 6),
                "by_model": by_model}


class ResultCache:
    """高频问题结果缓存（TTL + LRU 近似），复用 03-2/03-3 缓存机制。"""

    def __init__(self, ttl: int = Wo4Config.CACHE_TTL_S,
                 limit: int = Wo4Config.CACHE_MAX_ENTRIES) -> None:
        """初始化缓存容器与统计计数。"""
        self.ttl, self.limit = ttl, limit
        self._store: Dict[str, tuple] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(prompt: str, model: str, quant: str = "FP16") -> str:
        """生成缓存键：规范化 prompt + 模型 + 量化方案（避免跨方案污染）。"""
        norm = re.sub(r"\s+", "", prompt).lower()
        return hashlib.md5(f"{model}|{quant}|{norm}".encode()).hexdigest()

    def get(self, prompt: str, model: str,
            quant: str = "FP16") -> Optional[Dict]:
        """命中返回缓存响应并更新统计，过期自动失效。"""
        k = self.key(prompt, model, quant)
        with self._lock:
            item = self._store.get(k)
            if item and time.time() - item[1] < self.ttl:
                self.hits += 1
                return dict(item[0], cache_hit=True)
            if item:
                self._store.pop(k, None)
            self.misses += 1
            return None

    def put(self, prompt: str, model: str, value: Dict,
            quant: str = "FP16") -> None:
        """写入缓存；超过上限时清理最旧条目。"""
        k = self.key(prompt, model, quant)
        with self._lock:
            if len(self._store) >= self.limit:
                oldest = min(self._store, key=lambda x: self._store[x][1])
                self._store.pop(oldest, None)
            self._store[k] = (value, time.time())

    def stats(self) -> Dict:
        """返回命中率统计。"""
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0}


class ModelRouter:
    """中心-边缘任务路由器：按短码命中、复杂度、网络状态分配模型。"""

    SHORT_CODES = ["ERR04", "ERR02", "KM1", "QF2", "BF", "LOTO"]
    COMPLEX_HINTS = ["根因", "多源", "关联", "综合", "图谱", "跨系统"]

    def decide(self, prompt: str, offline: bool = False,
               confidence: float = 1.0) -> str:
        """返回目标模型键：center / edge14 / edge7。"""
        if offline or any(c in prompt.upper() for c in self.SHORT_CODES):
            return "edge7"
        if confidence < Wo3Confidence.THRESHOLD:
            return "center"
        if any(h in prompt for h in self.COMPLEX_HINTS):
            return "center"
        return "edge14"


class Wo3Confidence:
    """置信度阈值常量容器（与 03-3 保持一致）。"""
    THRESHOLD = 0.75


class HealthMonitor:
    """模型服务健康检查与异常重启决策器。"""

    def __init__(self) -> None:
        """初始化各服务的健康状态。"""
        self.state: Dict[str, Dict] = {
            m: {"healthy": True, "fails": 0, "restarts": 0,
                "last_check": time.time()} for m in Wo4Config.MODELS}

    def check(self, model: str, ok: bool) -> Optional[str]:
        """更新健康状态；连续失败超阈值时返回重启指令。"""
        s = self.state[model]
        s["fails"] = 0 if ok else s["fails"] + 1
        s["healthy"] = s["fails"] < Wo4Config.HEALTH_MAX_FAIL
        s["last_check"] = round(time.time(), 3)
        if s["fails"] >= Wo4Config.HEALTH_MAX_FAIL:
            s["restarts"] += 1
            s["fails"] = 0
            s["healthy"] = True
            return f"RESTART_{model.upper()}"
        return None

    def report(self) -> Dict:
        """输出健康检查快照。"""
        return json.loads(json.dumps(self.state, ensure_ascii=False))
