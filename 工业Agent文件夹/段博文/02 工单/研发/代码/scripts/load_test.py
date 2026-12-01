# -*- coding: utf-8 -*-
"""
并发压测脚本（MVP 检索生成链路的性能基线）
==========================================
目的：回答"这条链路到底能扛多少并发"，为工单03/04 的容量规划提供依据。
方法：固定 100 条黄金问题，按并发 1 / 4 / 8 / 16 / 32 各跑一轮，
      统计 QPS、平均时延、P95、P99 与错误数。

输出：
    优化/并发压测结果.csv
    优化/并发压测输出.txt

用法：python scripts/load_test.py
"""
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mvp_rag.config import SETTINGS       # noqa: E402
from src.mvp_rag.pipeline import MvpPipeline  # noqa: E402

CONCURRENCY_LEVELS = (1, 4, 8, 16, 32)


async def run_round(pl: MvpPipeline, queries, concurrency: int):
    """单轮压测：返回 (耗时列表, 错误数, 总墙钟时间)。"""
    sem = asyncio.Semaphore(concurrency)
    lat, errors = [], 0

    async def one(q):
        nonlocal errors
        async with sem:
            try:
                res = await asyncio.to_thread(pl.query, q)
                lat.append(res.latency_ms)
            except Exception:
                errors += 1

    start = time.perf_counter()
    await asyncio.gather(*(one(q) for q in queries))
    wall = time.perf_counter() - start
    return lat, errors, wall


def main():
    records = [json.loads(l) for l in open(SETTINGS.golden_path, encoding="utf-8").read().splitlines() if l.strip()]
    queries = [r["query"] for r in records]
    pl = MvpPipeline()
    pl.build_index()

    rows = []
    lines = ["并发压测（样本 %d 条/轮，预热 5 条）" % len(queries), "-" * 70]
    for q in queries[:5]:
        pl.query(q)   # 预热，避免首轮把建库成本算进时延

    for c in CONCURRENCY_LEVELS:
        lat, errors, wall = asyncio.run(run_round(pl, queries, c))
        lat_sorted = sorted(lat)
        p95 = lat_sorted[int(len(lat_sorted) * 0.95) - 1]
        p99 = lat_sorted[int(len(lat_sorted) * 0.99) - 1]
        qps = len(lat) / wall
        row = {
            "并发数": c, "请求数": len(queries), "成功": len(lat), "错误": errors,
            "墙钟秒": round(wall, 3), "QPS": round(qps, 1),
            "平均时延ms": round(statistics.mean(lat), 1),
            "P95ms": round(p95, 1), "P99ms": round(p99, 1),
        }
        rows.append(row)
        line = ("并发 %-3d | QPS %7.1f | 平均 %6.1fms | P95 %6.1fms | P99 %6.1fms | 错误 %d"
                % (c, qps, row["平均时延ms"], p95, p99, errors))
        print(line)
        lines.append(line)

    # 落盘 CSV + 文本
    out_dir = ROOT.parent.parent / "优化"
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "并发压测结果.csv"
    headers = list(rows[0].keys())
    with open(csv_path, "w", encoding="utf-8-sig") as f:
        f.write(",".join(headers) + "\n")
        for r in rows:
            f.write(",".join(str(r[h]) for h in headers) + "\n")

    lines.insert(0, "生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("")
    lines.append("结论：本链路为纯 CPU 轻量检索（无 GPU 推理），并发 8 时 QPS 见上表；"
                 "生产接入 Qwen-72B 后瓶颈将转移到模型推理，需按 token/s 重新压测。")
    (out_dir / "并发压测输出.txt").write_text("\n".join(lines), encoding="utf-8")
    print("[OK] 已写入", csv_path)


if __name__ == "__main__":
    main()
