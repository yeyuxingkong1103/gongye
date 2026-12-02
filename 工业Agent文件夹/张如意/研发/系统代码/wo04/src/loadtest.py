"""并发压测框架 + 本地小样本真实测量。

口径（重要）：
- 真跑的是「本地纯内存模拟请求」：字典检索 + 固定 5ms 模拟生成等待 + Token 计数。
- 得到的是调度/统计框架的真实墙钟数字，不是 vLLM/GPU/数据库的生产性能。
- 并发提升 3.2 倍目标需要同硬件、同测试集、同负载的基线对比；本机不具备，明确标注「未验证」。
"""
from __future__ import annotations

import json
import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parents[1] / "data" / "artifacts"

QUERIES = [
    "主起升变频器跳红灯报04怎么处理",
    "直流母线电压高怎么排查",
    "接触器打火吸不上",
    "PLC从站红灯闪烁掉线",
    "电机哼哼不转且发烫",
    "备件库存查询",
    "工单状态查询",
]
CASE_INDEX = {q[:4]: f"案例{i+1}" for i, q in enumerate(QUERIES)}
SIMULATED_GENERATION_S = 0.005  # 人为设定：每请求模拟 5ms 生成等待
OUTPUT_TOKENS = ["故障", "可能", "原因", "为", "请", "先", "执行", "LOTO", "停电", "验电"]

_CACHE: dict = {}


def _one_request(idx: int) -> dict:
    q = QUERIES[idx % len(QUERIES)]
    t0 = time.perf_counter()
    key = q[:4]
    hit = CASE_INDEX.get(key)
    retrieval_ms = (time.perf_counter() - t0) * 1000

    g0 = time.perf_counter()
    # 模拟生成 32 个 token；sleep 是人为设定的模拟等待，非真实模型推理
    parts = [OUTPUT_TOKENS[(idx + j) % len(OUTPUT_TOKENS)] for j in range(32)]
    time.sleep(SIMULATED_GENERATION_S)
    gen_ms = (time.perf_counter() - g0) * 1000

    total_ms = (time.perf_counter() - t0) * 1000
    return {
        "query": q,
        "retrieval_ms": round(retrieval_ms, 4),
        "generation_ms": round(gen_ms, 4),
        "latency_ms": round(total_ms, 4),
        "input_tokens": 32,
        "output_tokens": len(parts),
        "hit": hit is not None,
    }


def run_loadtest(concurrency: int = 10, n: int = 100, seed: int = 20261127) -> dict:
    """真实跑 n 个本地模拟请求，返回统计结果。"""
    random.seed(seed)
    latencies: list[float] = []
    retrievals: list[float] = []
    generations: list[float] = []
    out_tokens = 0
    w0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        for rec in ex.map(_one_request, range(n)):
            latencies.append(rec["latency_ms"])
            retrievals.append(rec["retrieval_ms"])
            generations.append(rec["generation_ms"])
            out_tokens += rec["output_tokens"]
    wall_s = time.perf_counter() - w0
    s = sorted(latencies)
    return {
        "concurrency": concurrency,
        "requests": n,
        "wall_seconds": round(wall_s, 4),
        "throughput_rps": round(n / wall_s, 2),
        "avg_latency_ms": round(statistics.mean(s), 3),
        "p50_latency_ms": round(s[int(0.50 * (n - 1))], 3),
        "p95_latency_ms": round(s[int(0.95 * (n - 1))], 3),
        "max_latency_ms": round(max(s), 3),
        "avg_retrieval_ms": round(statistics.mean(retrievals), 4),
        "avg_generation_ms": round(statistics.mean(generations), 3),
        "output_tokens_total": out_tokens,
        "token_speed_tok_s": round(out_tokens / (sum(generations) / 1000), 1),
    }


def concurrency_plan() -> list[dict]:
    return [
        {"users": 10, "scenario": "单班组并发提报", "gate": "p95 < 3s（设计目标，未实测）"},
        {"users": 50, "scenario": "单基地高峰", "gate": "p95 < 5s（设计目标，未实测）"},
        {"users": 100, "scenario": "三基地合计压力", "gate": "p95 < 8s（设计目标，未实测）"},
    ]


def build_all() -> dict:
    """跑 10/50/100 三档各 100 请求，写产物。"""
    if _CACHE:
        return _CACHE
    results = [run_loadtest(c, 100) for c in (10, 50, 100)]
    payload = {
        "module": "wo04",
        "measurement_scope": (
            "本地纯内存模拟：字典检索 + 人为设定 5ms 生成等待 + Token 计数；"
            "统计框架与墙钟时间为实测，非 vLLM/GPU/SCADA 生产性能"
        ),
        "simulated_generation_s_per_request": SIMULATED_GENERATION_S,
        "dataset": {"queries": QUERIES, "n_per_level": 100},
        "concurrency_plan": concurrency_plan(),
        "results": results,
        "token_speed_note": "token_speed 由模拟生成时长算出，不代表 GPU token/s",
        "target_3_2x": {
            "status": "未验证",
            "reason": "工单要求同硬件/同测试集/同负载对比；本机无 72B/vLLM 可跑，缺优化前基线，禁止声称提升 3.2 倍",
        },
        "gpu_vram_utilization": "未实测（无可用 GPU 模型服务）",
        "graph_db_latency": "未实测（Neo4j daemon 未启动）",
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "wo04_loadtest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _CACHE.update(payload)
    return payload
