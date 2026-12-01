"""Prometheus 指标：请求量、成功率、时延、节点耗时、Token 成本、缓存与安全拦截。"""
import logging
from typing import Dict

try:
    from prometheus_client import (CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge,
                                   Histogram, generate_latest)
    _ENABLED = True
except Exception:  # 极端精简镜像未装 prometheus_client 时降级
    _ENABLED = False
    CONTENT_TYPE_LATEST = "text/plain"
logger = logging.getLogger(__name__)

if _ENABLED:
    REGISTRY = CollectorRegistry()
    REQUESTS = Counter("agent_requests_total", "HTTP 请求总数", ["path", "method", "status"], registry=REGISTRY)
    DIAGNOSES = Counter("agent_diagnoses_total", "诊断次数", ["route", "result"], registry=REGISTRY)
    SAFETY_BLOCKS = Counter("agent_safety_blocks_total", "安全拦截次数", ["rule"], registry=REGISTRY)
    HANDOVERS = Counter("agent_handover_total", "低置信度转人工次数", registry=REGISTRY)
    WORKORDERS = Counter("agent_workorders_total", "工单创建次数", ["base"], registry=REGISTRY)
    CACHE_HITS = Counter("agent_cache_hits_total", "缓存命中次数", registry=REGISTRY)
    CACHE_MISSES = Counter("agent_cache_misses_total", "缓存未命中次数", registry=REGISTRY)
    TOKENS = Counter("agent_llm_tokens_total", "模型 Token 数", ["route", "direction"], registry=REGISTRY)
    COST = Counter("agent_llm_cost_yuan_total", "模型调用成本（元）", ["route"], registry=REGISTRY)
    LATENCY = Histogram("agent_http_latency_seconds", "HTTP 时延", ["path"],
                        buckets=(0.05, 0.1, 0.3, 0.5, 1, 2, 3, 5, 8, 13, 30), registry=REGISTRY)
    NODE_LATENCY = Histogram("agent_node_latency_ms", "Agent 节点耗时（毫秒）", ["node"],
                             buckets=(5, 20, 50, 100, 200, 500, 1000, 3000, 8000), registry=REGISTRY)
    E2E = Histogram("agent_e2e_seconds", "Agent 端到端耗时", buckets=(0.2, 0.5, 1, 2, 3, 5, 8, 13, 20),
                    registry=REGISTRY)
    ACTIVE = Gauge("agent_active_requests", "当前并发请求数", registry=REGISTRY)
else:  # pragma: no cover
    REGISTRY = None


def observe_request(path: str, method: str, status: int, seconds: float) -> None:
    """记录一次 HTTP 请求。"""
    if not _ENABLED:
        return
    REQUESTS.labels(path=path, method=method, status=str(status)).inc()
    LATENCY.labels(path=path).observe(seconds)


def observe_node(node: str, ms: float) -> None:
    """记录 Agent 单节点耗时。"""
    if _ENABLED:
        NODE_LATENCY.labels(node=node).observe(ms)


def record_diagnosis(route: str, result: str, seconds: float) -> None:
    """记录诊断结果与端到端耗时。"""
    if not _ENABLED:
        return
    DIAGNOSES.labels(route=route, result=result).inc()
    E2E.observe(seconds)


def record_tokens(route: str, tokens_in: int, tokens_out: int, cost: float) -> None:
    """记录 Token 与成本。"""
    if not _ENABLED:
        return
    TOKENS.labels(route=route, direction="input").inc(tokens_in)
    TOKENS.labels(route=route, direction="output").inc(tokens_out)
    COST.labels(route=route).inc(cost)


def record_cache(hit: bool) -> None:
    """记录缓存命中/未命中。"""
    if _ENABLED:
        (CACHE_HITS if hit else CACHE_MISSES).inc()


def record_safety(rule: str) -> None:
    """记录安全拦截。"""
    if _ENABLED:
        SAFETY_BLOCKS.labels(rule=rule).inc()


def record_handover() -> None:
    """记录转人工。"""
    if _ENABLED:
        HANDOVERS.inc()


def record_workorder(base: str) -> None:
    """记录工单创建。"""
    if _ENABLED:
        WORKORDERS.labels(base=base).inc()


def update_active(delta: int) -> None:
    """并发请求计数增减。"""
    if _ENABLED:
        ACTIVE.inc(delta)


def render() -> bytes:
    """输出 Prometheus 文本格式。"""
    if not _ENABLED:
        return b"# prometheus_client not installed\n"
    return generate_latest(REGISTRY)


def content_type() -> str:
    """Prometheus 内容类型。"""
    return CONTENT_TYPE_LATEST


def snapshot() -> Dict:
    """关键指标快照，给监控面板使用（不依赖 Prometheus 抓取）。"""
    return {"enabled": _ENABLED, "note": "抓取 /metrics 获取完整指标"}
