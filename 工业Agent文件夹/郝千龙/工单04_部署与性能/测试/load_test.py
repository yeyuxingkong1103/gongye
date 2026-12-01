# -*- coding: utf-8 -*-
"""HTTP 压测脚本（JMeter 的本地替代执行器）。

用途：在无 JMeter 二进制环境下，用 asyncio 产生同等压力，测量 QPS / P50 /
P95 / P99 / 错误率，并生成可视化 HTML 报告。

注意：本脚本只是"压测执行器"，正式验收同时提供 tests/jmeter/diagnose_api.jmx，
两者请求模型一致（POST /api/v1/diagnose，X-API-Key 鉴权）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx

QUERIES = [
    "主起升变频器跳红灯报04", "PLC从站BF红灯闪烁掉线", "主接触器KM1打火吸不上",
    "电机哼哼不转且发烫", "编码器信号跳变", "断路器频繁跳闸",
    "电机轴承温度80度", "变频器散热风扇异响",
]


class LoadTester:
    """分级并发压测。"""

    def __init__(self, url: str, api_key: str, duration: float = 6.0) -> None:
        self.url = url.rstrip("/") + "/api/v1/diagnose"
        self.api_key = api_key
        self.duration = duration

    # ------------------------------------------------------------------
    async def _worker(self, client: httpx.AsyncClient, worker_id: int,
                      deadline: float, latencies: List[float], errors: List[str],
                      counter: Dict[str, int]) -> None:
        idx = 0
        while time.perf_counter() < deadline:
            query = f"{QUERIES[(worker_id + idx) % len(QUERIES)]} #{worker_id}-{idx}"
            payload = {"query": query, "session_id": f"load-{worker_id}-{idx}"}
            t0 = time.perf_counter()
            try:
                resp = await client.post(self.url, json=payload,
                                         headers={"X-API-Key": self.api_key})
                elapsed = (time.perf_counter() - t0) * 1000
                if resp.status_code == 200:
                    latencies.append(elapsed)
                    counter["success"] += 1
                else:
                    errors.append(f"HTTP {resp.status_code}")
                    counter["error"] += 1
            except Exception as exc:                     # noqa: BLE001
                counter["error"] += 1
                errors.append(f"{type(exc).__name__}: {exc}")
            idx += 1

    # ------------------------------------------------------------------
    async def run_level(self, concurrency: int) -> Dict[str, Any]:
        latencies: List[float] = []
        errors: List[str] = []
        counter = {"success": 0, "error": 0}
        limits = httpx.Limits(max_connections=concurrency + 20,
                              max_keepalive_connections=concurrency + 20)
        timeout = httpx.Timeout(60.0)
        async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
            # 预热：避免把模型冷启动算进压测
            await client.post(self.url, json={"query": "预热 ERR04"},
                              headers={"X-API-Key": self.api_key})
            deadline = time.perf_counter() + self.duration
            t0 = time.perf_counter()
            await asyncio.gather(*[
                self._worker(client, i, deadline, latencies, errors, counter)
                for i in range(concurrency)
            ])
            wall = time.perf_counter() - t0
        latencies.sort()

        def pick(p: float) -> float:
            if not latencies:
                return 0.0
            idx = min(len(latencies) - 1, max(0, int(len(latencies) * p) - 1))
            return round(latencies[idx], 2)

        total = counter["success"] + counter["error"]
        return {
            "concurrency": concurrency,
            "duration_s": round(wall, 2),
            "requests": total,
            "success": counter["success"],
            "errors": counter["error"],
            "error_rate": round(counter["error"] / total, 4) if total else 1.0,
            "qps": round(counter["success"] / wall, 2) if wall else 0.0,
            "avg_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "p50_ms": pick(0.50), "p95_ms": pick(0.95), "p99_ms": pick(0.99),
            "max_ms": round(max(latencies), 2) if latencies else 0.0,
            "sample_errors": errors[:5],
        }

    # ------------------------------------------------------------------
    async def run(self, levels: List[int]) -> Dict[str, Any]:
        results = []
        for level in levels:
            print(f"[load] concurrency={level} ...", flush=True)
            results.append(await self.run_level(level))
        report = {
            "target": self.url,
            "mode": "python-asyncio (JMeter-equivalent executor)",
            "levels": results,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "env_note": "单机 CPU 推理（BGE-base + FAISS HNSW），未启用 GPU",
        }
        out = Path("storage/load_test_report.json")
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        self._write_html(report)
        return report

    @staticmethod
    def _write_html(report: Dict[str, Any]) -> None:
        """生成可截图的可视化压测报告（纯内联 SVG，无外部依赖）。"""
        levels = report["levels"]
        width, height, pad = 900, 380, 60
        max_qps = max([x["qps"] for x in levels] + [1])
        points = []
        for i, item in enumerate(levels):
            x = pad + i * ((width - 2 * pad) / max(1, len(levels) - 1))
            y = height - pad - (item["qps"] / max_qps) * (height - 2 * pad)
            points.append((x, y, item))
        polyline = " ".join(f"{x},{y}" for x, y, _ in points)
        bars, labels = [], []
        for x, y, item in points:
            bars.append(f'<rect x="{x-28}" y="{y}" width="56" height="{height-pad-y}" '
                        f'fill="#2563eb" opacity="0.18" rx="4"></rect>'
                        f'<text x="{x}" y="{y-10}" text-anchor="middle" font-size="13" '
                        f'fill="#1e3a8a">{item["qps"]}</text>')
            labels.append(f'<text x="{x}" y="{height-pad+22}" text-anchor="middle" '
                          f'font-size="12" fill="#475569">并发 {item["concurrency"]}</text>')
        rows = "".join(
            f"<tr><td>{x['concurrency']}</td><td>{x['requests']}</td><td>{x['qps']}</td>"
            f"<td>{x['p50_ms']}</td><td>{x['p95_ms']}</td><td>{x['p99_ms']}</td>"
            f"<td>{x['error_rate']*100:.2f}%</td></tr>" for x in levels)
        html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>压测报告</title><style>
body{{font-family:'Microsoft YaHei',Arial,sans-serif;background:#f8fafc;margin:0;padding:28px;color:#0f172a}}
.card{{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:22px;margin-bottom:18px}}
h1{{font-size:22px;margin:0 0 6px}} .sub{{color:#64748b;font-size:13px}}
table{{width:100%;border-collapse:collapse;font-size:14px}} th,td{{padding:9px 10px;border-bottom:1px solid #eef2f7;text-align:center}}
th{{background:#f1f5f9;color:#334155}}
</style></head><body>
<div class="card"><h1>工业诊断 Agent 压测报告（QPS）</h1>
<div class="sub">目标：{report['target']}　执行器：{report['mode']}　环境：{report['env_note']}</div>
<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<line x1="{pad}" y1="{height-pad}" x2="{width-pad}" y2="{height-pad}" stroke="#cbd5e1"></line>
{''.join(bars)}{''.join(labels)}
<polyline points="{polyline}" fill="none" stroke="#2563eb" stroke-width="3"></polyline>
</svg></div>
<div class="card"><table><thead><tr><th>并发</th><th>请求数</th><th>QPS</th><th>P50(ms)</th>
<th>P95(ms)</th><th>P99(ms)</th><th>错误率</th></tr></thead><tbody>{rows}</tbody></table></div>
</body></html>"""
        Path("docs/load_test_report.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default="dev-key")
    parser.add_argument("--duration", type=float, default=6.0)
    parser.add_argument("--levels", default="1,5,10,20,30")
    args = parser.parse_args()
    tester = LoadTester(args.url, args.api_key, args.duration)
    result = asyncio.run(tester.run([int(x) for x in args.levels.split(",")]))
    for row in result["levels"]:
        print(f"并发{row['concurrency']:>3}  QPS={row['qps']:>6}  P95={row['p95_ms']:>8}ms  "
              f"错误率={row['error_rate']*100:.2f}%")
