# -*- coding: utf-8 -*-
"""压力测试：并发调用 /api/retrieve，统计吞吐、延迟分位与错误率。

前置：`python run.py --port 8032` 已启动。
运行：python 压力测试/stress_test.py
"""
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8032"
OUT = Path(__file__).resolve().parent
QUERIES = [
    "轴承座温度八十多度，听诊有沙沙声", "电机嗡嗡响，一相电流几乎没有",
    "PLC 控制柜温度超过多少要处理", "塑壳断路器的安全库存线是多少",
    "设备编号 EJ2-A01-M-003 是哪台设备", "停送电能不能电话约好时间直接操作",
    "变频器报 F30001 过流", "行车一送就跳合不上闸",
]


def one(query: str) -> float:
    """单次请求耗时（毫秒），失败返回 -1。"""
    start = time.perf_counter()
    try:
        resp = requests.get(f"{BASE}/api/retrieve", params={"q": query, "topk": 3}, timeout=30)
        return (time.perf_counter() - start) * 1000 if resp.status_code == 200 else -1
    except Exception:  # noqa: BLE001 - 压测统计错误率
        return -1


def pct(values, p):
    """线性插值分位数。"""
    ordered = sorted(values)
    pos = (len(ordered) - 1) * p / 100
    low, high = int(pos), min(int(pos) + 1, len(ordered) - 1)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (pos - low), 2)


def main() -> None:
    """8 并发 × 40 轮 = 320 次请求。"""
    workers, rounds = 8, 40
    tasks = [QUERIES[i % len(QUERIES)] for i in range(workers * rounds)]
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, tasks))
    elapsed = time.perf_counter() - start
    ok = [value for value in results if value >= 0]
    errors = len(results) - len(ok)
    report = {
        "concurrency": workers, "total_requests": len(tasks), "duration_s": round(elapsed, 2),
        "qps": round(len(tasks) / elapsed, 2), "errors": errors,
        "error_rate": round(errors / len(tasks) * 100, 2),
        "avg_ms": round(statistics.mean(ok), 2) if ok else 0,
        "p50_ms": pct(ok, 50) if ok else 0, "p95_ms": pct(ok, 95) if ok else 0,
        "p99_ms": pct(ok, 99) if ok else 0, "max_ms": round(max(ok), 2) if ok else 0,
    }
    (OUT / "压力测试结果.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# 03-2 压力测试结果", "",
        f"- 并发数：{report['concurrency']}",
        f"- 请求总数：{report['total_requests']}",
        f"- 总耗时：{report['duration_s']} s",
        f"- 吞吐：{report['qps']} QPS",
        f"- 错误数：{report['errors']}（{report['error_rate']}%）",
        f"- 平均：{report['avg_ms']} ms",
        f"- P50：{report['p50_ms']} ms",
        f"- P95：{report['p95_ms']} ms",
        f"- P99：{report['p99_ms']} ms",
        f"- 最大：{report['max_ms']} ms", "",
        "> 说明：压测走 /api/retrieve（每次真实执行改写 + 三路召回 + 精排，不走缓存），",
        "> 因此数值反映的是检索链路真实负载；单机 uvicorn 单进程，CPU 为共享资源。",
    ]
    (OUT / "压力测试结果.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
