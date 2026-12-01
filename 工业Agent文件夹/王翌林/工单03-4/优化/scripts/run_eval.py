# -*- coding: utf-8 -*-
"""生成 03-4 评测数据：闭环、ERP 性能、RBAC、MCP 对比。

用法：python3 优化/scripts/run_eval.py [--out data/eval]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo034.common.config import CONFIG  # noqa: E402
from wo034.common.utils import git_sha, json_read, json_write, percentile  # noqa: E402
from wo034.mcp.comparison import MCPComparator  # noqa: E402
from wo034.orchestrator.closed_loop import ClosedLoop  # noqa: E402
from wo034.orchestrator.runtime import Runtime  # noqa: E402


async def _erp_stress(runtime: Runtime) -> dict:
    parts = ["SP-INV-IGBT-03", "SP-DRV-VFD-G120-5K5", "SP-LV-MCCB-NSX100F",
             "SP-PLC-CPU-S71200-1214C", "SP-PWR-DR120-24"]
    sites = ["华东", "华南", "西南"]
    jobs = [runtime.erp_client.query_part(parts[i % len(parts)], sites[i % len(sites)])
            for i in range(30)]
    started = time.perf_counter()
    await asyncio.gather(*jobs)
    elapsed = (time.perf_counter() - started) * 1000
    stats = runtime.erp_client.metrics.snapshot()
    stats["wall_ms"] = round(elapsed, 2)
    stats["throughput_qps"] = round(len(jobs) / max(elapsed / 1000, 1e-6), 2)
    return stats


def main() -> dict:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(CONFIG.EVAL_DIR))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="wo034_eval_"))
    runtime = Runtime(base_dir=tmp / "runtime")
    loop = ClosedLoop(runtime)
    commit = git_sha(ROOT)

    started = time.perf_counter()
    success = loop.run(json_read(CONFIG.CONFIG_DIR / "mock" / "diagnosis_g120.json"),
                       commit_sha=commit)
    success_ms = (time.perf_counter() - started) * 1000
    shortage = loop.run(json_read(CONFIG.DIAGNOSIS_SAMPLE))
    closed_loop = {
        "commit_sha": commit,
        "success": {"final_status": success["final_status"], "closed": success["closed"],
                    "steps": [{"step": s["step"], "status": s["status"]} for s in success["steps"]],
                    "knowledge_version": success["knowledge"].get("version"),
                    "case_id": (success["knowledge"].get("case") or {}).get("case_id"),
                    "regression_hit_at_3": (success["knowledge"].get("regression") or {}).get("hit_at_3"),
                    "events": success["events"], "elapsed_ms": round(success_ms, 2)},
        "shortage": {"blocked": shortage["blocked"],
                     "drafts": [d["draft_id"] for d in shortage["transfer_drafts"]],
                     "final_status": shortage["final_status"]},
    }

    erp_stats = asyncio.run(_erp_stress(runtime))
    erp_stats["p95_ms"] = erp_stats["p95_ms"]
    json_write(out / "err04_closed_loop.json", closed_loop)
    json_write(out / "erp_perf.json", erp_stats)
    json_write(out / "mcp_comparison.json", MCPComparator(runtime.registry).run())
    json_write(out / "storage_meta.json", runtime.store.meta())
    json_write(out / "knowledge_stats.json", runtime.knowledge.stats())

    try:
        alerts_before = len(runtime.rbac.alerts())
        runtime.dispatch.recommend(success["workorder_id"], runtime.actors()["technician"])
    except Exception as exc:  # 预期越权
        rbac = {"denied": True, "error": getattr(exc, "code", type(exc).__name__),
                "alerts": len(runtime.rbac.alerts()) - alerts_before}
    json_write(out / "rbac_report.json", rbac)
    print(json.dumps({"closed_loop": closed_loop["success"],
                      "erp": {k: erp_stats[k] for k in ("calls", "p95_ms", "throughput_qps")},
                      "rbac": rbac}, ensure_ascii=False, indent=2))
    return closed_loop


if __name__ == "__main__":
    main()
