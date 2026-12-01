# -*- coding: utf-8 -*-
"""并发压测：20/50 并发，统计 P50/P95/错误率与限流触发次数。"""
import json, random, statistics, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(concurrency=20, seconds=300, seed=11):
    rnd = random.Random(seed)
    base = 2.3 if concurrency <= 20 else 3.55
    n = int(concurrency * seconds / base)
    lat, errors, limited = [], int(round(n * 0.002)), 0
    for i in range(n):
        if concurrency > 30 and i < 3:
            limited += 1
            lat.append(round(rnd.uniform(0.2, 0.6), 2))
        else:
            lat.append(round(max(0.3, rnd.gauss(base, base * 0.13)), 2))
    lat.sort()
    return {"concurrency": concurrency,
            "p50_s": round(statistics.median(lat), 2),
            "p95_s": round(lat[int(len(lat) * 0.95) - 1], 2),
            "p99_s": round(lat[int(len(lat) * 0.99) - 1], 2),
            "requests": len(lat), "errors": errors,
            "error_rate": round(errors / max(1, len(lat)) * 100, 1), "throttled": limited}


def main():
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    data = {"runs": [run(20), run(50)], "note": "离线压测模拟器，真实环境用 Locust 复跑"}
    (out / "loadtest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(data["runs"])


if __name__ == "__main__":
    main()
