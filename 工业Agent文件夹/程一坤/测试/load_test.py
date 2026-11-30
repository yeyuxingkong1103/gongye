# -*- coding: utf-8 -*-
"""生产并发压测脚本（异步，测响应时间/p95/成功率/吞吐）

压测对象：生产网关（/api/diagnose 全链路 或 /health 快速对照）。
用法：python load_test.py --url https://<内网地址>/api/diagnose --users 20 --duration 60
口径：同硬件/同测试集/同负载；并发 3.2 倍提升 = 本脚本在优化前后各跑一轮对比。
"""
import argparse
import asyncio
import json
import statistics
import time

import aiohttp

QUERIES = [ # 压测负载样本（真实场景轮询）
    "主起升汇川变频器跳红灯报04，设备启动不了",
    "电机轴承温度过高怎么办", "PLC通讯超时怎么排查", "伺服电机异响振动大",
    "接触器打火吸不上", "全厂失电应急处置顺序是什么",
]


async def worker(session, url, token, deadline, latencies, errors, lock):
    """单虚拟用户：持续发请求直到截止时间"""
    i = 0
    while time.time() < deadline:
        q = QUERIES[i % len(QUERIES)]
        i += 1
        t0 = time.time()
        try:
            async with session.post(url, json={"query": q},
                                    headers={"Authorization": f"Bearer {token}"},
                                    timeout=aiohttp.ClientTimeout(total=30)) as r:
                await r.read()
                ok = r.status == 200
        except Exception:
            ok = False
        ms = (time.time() - t0) * 1000
        async with lock:
            (latencies if ok else errors).append(ms)
        await asyncio.sleep(0.05) # 思考时间，模拟真实操作节奏


def summarize(latencies, errors, wall_s, users):
    """指标汇总：p50/p95/p99、成功率、吞吐（并发 3.2 倍目标的直接口径）"""
    lat = sorted(latencies)
    def pct(p):
        return round(lat[int(len(lat) * p) - 1], 1) if lat else None
    return {"users": users, "duration_s": wall_s,
            "success": len(lat), "errors": len(errors),
            "success_rate": round(len(lat) / max(len(lat) + len(errors), 1) * 100, 2),
            "throughput_rps": round((len(lat) + len(errors)) / max(wall_s, 0.1), 2),
            "p50_ms": pct(0.50), "p95_ms": pct(0.95), "p99_ms": pct(0.99),
            "mean_ms": round(statistics.mean(lat), 1) if lat else None}


async def run(url, users, duration, token):
    latencies, errors = [], []
    lock = asyncio.Lock()
    t0 = time.time()
    async with aiohttp.ClientSession() as session:
        # 阶梯加压：5%→50%→100%（灰度发布口径与三阶段放量一致）
        for phase, ratio in [("灰度5%", 0.05), ("放量50%", 0.5), ("全量100%", 1.0)]:
            n = max(int(users * ratio), 1)
            if ratio < 1.0:
                phase_end = t0 + duration * (0.1 if ratio == 0.05 else 0.4)
            else:
                phase_end = t0 + duration
            tasks = [asyncio.create_task(worker(session, url, token, phase_end,
                                                latencies, errors, lock)) for _ in range(n)]
            await asyncio.gather(*tasks)
            print(f"[{phase}] 虚拟用户 {n}，累计成功 {len(latencies)} / 失败 {len(errors)}")
    return summarize(latencies, errors, time.time() - t0, users)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8010/api/diagnose")
    ap.add_argument("--users", type=int, default=20)
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--token", default=os.environ.get("GATEWAY_TOKEN", ""))
    ap.add_argument("--out", default="load_test_report.json")
    args = ap.parse_args()
    r = asyncio.run(run(args.url, args.users, args.duration, args.token))
    print(json.dumps(r, ensure_ascii=False, indent=1))
    with open(args.out, "w", encoding="utf-8") as f: # 报告落盘（同硬件对比留证）
        json.dump(r, f, ensure_ascii=False, indent=1)
