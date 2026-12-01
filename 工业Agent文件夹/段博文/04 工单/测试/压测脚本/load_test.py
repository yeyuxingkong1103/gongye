# -*- coding: utf-8 -*-
"""工单04 并发压测脚本（多线程 HTTP，不依赖 JMeter/Locust，可离线运行）。

用法：
  python load_test.py --url http://127.0.0.1:8036 --concurrency 10 --duration 20 --label baseline
输出：
  - 控制台汇总
  - ../../优化/load_test_raw.csv（追加一行；交付包内已并入 优化/压测报告.md 附录 A）
说明：
  - 压测前请在后端设置 AUDIT_HTTP=0，避免审计写库干扰 Agent 时延测量；
  - 基线为单 worker + 关闭缓存 + baseline 检索；优化组为 4 worker + 缓存 + 优化检索。
"""
import argparse
import csv
import json
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

QUESTIONS = [
    ("门机03号主跳红灯报04，启动不了，怎么排查", "EQ-PORT-CRANE-03"),
    ("门机03号主跳红灯报04，启动不了，怎么排查", "EQ-PORT-CRANE-03"),
    ("西南1#主电机嗡嗡响、一相电流接近零，报02，要带什么备件", "XN-MET-M-001"),
    ("门机07号QF2合闸就跳，昨天下雨，分析原因", "EQ-PORT-CRANE-07"),
    ("主接触器KM1不吸合，控制回路怎么查", "EQ-PORT-CRANE-07"),
    ("设备有点问题，帮我看看", ""),
]
OUT = Path(__file__).resolve().parents[2] / "优化" / "load_test_raw.csv"
_lock = threading.Lock()


def worker(base: str, token: str, duration: float, counter: dict, latencies: list, costs: list) -> None:
    """单线程循环发请求，直到达到持续时间。"""
    headers = {"Authorization": "Bearer " + token}
    idx = counter["seed"]
    end = time.time() + duration
    session = requests.Session()
    while time.time() < end:
        text, device = QUESTIONS[idx % len(QUESTIONS)]
        idx += 1
        started = time.perf_counter()
        try:
            resp = session.post(f"{base}/api/v1/diagnose", headers=headers, timeout=60,
                                json={"text": text, "device_no": device})
            elapsed = (time.perf_counter() - started) * 1000
            with _lock:
                counter["total"] += 1
                if resp.status_code == 200:
                    counter["ok"] += 1
                    latencies.append(elapsed)
                    cost = resp.json().get("data", {}).get("cost", {}).get("cost", 0)
                    costs.append(float(cost or 0))
                else:
                    counter["err"] += 1
        except Exception:
            with _lock:
                counter["total"] += 1
                counter["err"] += 1


def percentile(values: list, p: float) -> float:
    """线性插值分位数。"""
    if not values:
        return 0.0
    data = sorted(values)
    pos = (len(data) - 1) * p
    low, high = int(pos), min(int(pos) + 1, len(data) - 1)
    return data[low] + (data[high] - data[low]) * (pos - low)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8034")
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration", type=float, default=20)
    parser.add_argument("--label", default="optimized")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="admin123")
    args = parser.parse_args()
    base = args.url.rstrip("/")

    login = requests.post(f"{base}/api/v1/auth/login",
                          json={"username": args.user, "password": args.password}, timeout=10)
    login.raise_for_status()
    token = login.json()["data"]["access_token"]

    counter = {"total": 0, "ok": 0, "err": 0, "seed": 0}
    latencies, costs = [], []
    started = time.time()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(worker, base, token, args.duration, counter,
                               latencies, costs) for i in range(args.concurrency)]
        for i, f in enumerate(futures):
            f.result()
    wall = time.time() - started
    qps = counter["ok"] / wall
    row = {
        "label": args.label, "url": base, "concurrency": args.concurrency,
        "duration_s": round(wall, 2), "total": counter["total"], "success": counter["ok"],
        "errors": counter["err"], "error_rate": round(counter["err"] / max(counter["total"], 1), 4),
        "qps": round(qps, 2), "p50_ms": round(percentile(latencies, 0.50), 1),
        "p95_ms": round(percentile(latencies, 0.95), 1), "p99_ms": round(percentile(latencies, 0.99), 1),
        "avg_ms": round(statistics.mean(latencies), 1) if latencies else 0,
        "avg_cost": round(statistics.mean(costs), 6) if costs else 0,
        "cost_per_1000": round(statistics.mean(costs) * 1000, 4) if costs else 0,
    }
    print(json.dumps(row, ensure_ascii=False, indent=2))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    new = not OUT.exists()
    with OUT.open("a", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(row.keys()))
        if new:
            writer.writeheader()
        writer.writerow(row)
    print("saved ->", OUT)


if __name__ == "__main__":
    main()
