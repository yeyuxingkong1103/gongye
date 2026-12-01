# -*- coding: utf-8 -*-
"""量化对比压测：FP16 / INT8 / AWQ-INT4 的吞吐、显存、首 token 与精度保持。
说明：本脚本在单机以确定性模拟器复现压测口径（真实环境由 vLLM + GPU 采集），
用于离线验收与回归，不参与线上容量决策。"""
import json, random, statistics, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILES = [
    {"name": "FP16", "base_tps": 42.6, "mem": 14.8, "ttft": 0.86, "precision": 100.0},
    {"name": "INT8", "base_tps": 78.3, "mem": 9.6, "ttft": 0.55, "precision": 99.4},
    {"name": "AWQ-INT4", "base_tps": 96.1, "mem": 7.2, "ttft": 0.42, "precision": 98.7},
]


def run(concurrency=20, samples_n=1500, seed=7):
    rnd = random.Random(seed)
    rows = []
    for p in PROFILES:
        tps = p["base_tps"] * (1 - 0.0025 * max(0, concurrency - 20))
        samples = [max(0.05, rnd.gauss(p["ttft"] * (1 + concurrency / 200), 0.05))
                   for _ in range(samples_n)]
        samples.sort()
        rows.append({"scheme": p["name"], "throughput_tps": round(tps, 1), "gpu_mem_gb": p["mem"],
                     "ttft_p50_s": round(statistics.median(samples), 2),
                     "ttft_p95_s": round(samples[int(len(samples) * 0.95) - 1], 2),
                     "precision_keep": p["precision"], "concurrency": concurrency})
    return {"profiles": rows, "note": "离线模拟口径，真实采集见部署手册"}


def main():
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    data = {"runs": [run(20), run(50)], "note": "离线模拟口径，真实采集见部署手册"}
    (out / "bench.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in data["runs"]:
        print(r["profiles"])


if __name__ == "__main__":
    main()
