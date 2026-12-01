"""并发压测脚本（工单04 任务5：生产环境性能压测）。

用纯 Python 线程池模拟多用户并发，统计 QPS、成功率与 p50/p95/p99 时延，
不依赖 JMeter，结果落盘 JSON，可直接写入压测报告。

用法：
  set PYTHONPATH=src
  python scripts/load_test.py --base-url http://127.0.0.1:8010 --mode health --concurrency 20 --requests 200
  python scripts/load_test.py --base-url http://127.0.0.1:8010 --mode retrieve --concurrency 10 --requests 60
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import httpx

# 压测请求体（retrieve / diagnose 共用一条真实工业故障问题）
RETRIEVE_BODY = {"query": "主起升汇川变频器跳红灯报04，需要换什么备件", "config": "hybrid", "top_k": 3}
DIAGNOSE_BODY = {"query": "主起升汇川变频器跳红灯报04，设备启动不了"}


class LoadTester:
    """固定并发数压测器：每个线程独立 HTTP 连接，统计端到端时延。"""

    def __init__(self, base_url: str, mode: str = "health", timeout: float = 180.0):
        self.base_url = base_url.rstrip("/")
        self.mode = mode
        self.timeout = timeout

    def _request_once(self, client: httpx.Client) -> tuple[bool, float]:
        """发一次请求，返回 (是否成功, 时延毫秒)。"""
        t0 = time.perf_counter()
        try:
            if self.mode == "health":
                r = client.get(f"{self.base_url}/health")
            elif self.mode == "retrieve":
                r = client.post(f"{self.base_url}/retrieve", json=RETRIEVE_BODY)
            elif self.mode == "diagnose":
                r = client.post(f"{self.base_url}/diagnose", json=DIAGNOSE_BODY)
            else:
                raise ValueError(f"未知 mode: {self.mode}")
            ok = r.status_code == 200
        except Exception:  # noqa: BLE001 —— 超时/连接失败都记为失败样本
            ok = False
        return ok, (time.perf_counter() - t0) * 1000

    def run(self, concurrency: int, total: int) -> dict:
        """并发执行 total 次请求，输出统计指标。"""
        # 预热：缓存/模型加载不计入正式统计
        with httpx.Client(timeout=self.timeout) as warm:
            self._request_once(warm)

        results: list[tuple[bool, float]] = []
        t_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool, \
                httpx.Client(timeout=self.timeout, limits=httpx.Limits(max_connections=concurrency)) as client:
            futures = [pool.submit(self._request_once, client) for _ in range(total)]
            results = [f.result() for f in futures]
        wall = time.perf_counter() - t_start

        lat = sorted(ms for _, ms in results)
        ok_cnt = sum(1 for ok, _ in results if ok)

        def pct(p: float) -> float:
            if not lat:
                return 0.0
            idx = min(len(lat) - 1, max(0, int(round(p * (len(lat) - 1)))))
            return round(lat[idx], 1)

        return {
            "mode": self.mode,
            "concurrency": concurrency,
            "requests": total,
            "success": ok_cnt,
            "success_rate": round(ok_cnt / total * 100, 2) if total else 0.0,
            "qps": round(total / wall, 2) if wall > 0 else 0.0,
            "avg_ms": round(statistics.fmean(lat), 1) if lat else 0.0,
            "p50_ms": pct(0.50),
            "p95_ms": pct(0.95),
            "p99_ms": pct(0.99),
            "wall_s": round(wall, 2),
        }


def main() -> None:
    ap = argparse.ArgumentParser(description="工业诊断 Agent 并发压测")
    ap.add_argument("--base-url", default="http://127.0.0.1:8010")
    ap.add_argument("--mode", default="health", choices=["health", "retrieve", "diagnose"])
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--requests", type=int, default=100)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    tester = LoadTester(args.base_url, args.mode)
    stat = tester.run(args.concurrency, args.requests)
    stat["at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(json.dumps(stat, ensure_ascii=False, indent=2))
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(stat, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
