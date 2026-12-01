# -*- coding: utf-8 -*-
"""闭环演示脚本：成功链路 / 缺件阻断链路。

用法：
    python3 测试/scripts/demo_closed_loop.py --scenario success
    python3 测试/scripts/demo_closed_loop.py --scenario shortage
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo034.common.config import CONFIG  # noqa: E402
from wo034.common.utils import git_sha, json_read  # noqa: E402
from wo034.orchestrator.closed_loop import ClosedLoop  # noqa: E402
from wo034.orchestrator.runtime import Runtime  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["success", "shortage"], default="success")
    parser.add_argument("--reuse-dir", default="", help="复用已有 data 目录（默认临时目录）")
    args = parser.parse_args()
    base = Path(args.reuse_dir) if args.reuse_dir else Path(tempfile.mkdtemp(prefix="wo034_demo_"))
    runtime = Runtime(base_dir=base / "runtime")
    diagnosis = json_read(CONFIG.CONFIG_DIR / "mock" / "diagnosis_g120.json") \
        if args.scenario == "success" else json_read(CONFIG.DIAGNOSIS_SAMPLE)
    result = ClosedLoop(runtime).run(diagnosis, commit_sha=git_sha(ROOT))
    summary = {
        "scenario": args.scenario, "workorder_id": result["workorder_id"],
        "blocked": result["blocked"], "final_status": result["final_status"],
        "steps": [{"step": s["step"], "status": s["status"]} for s in result["steps"]],
    }
    if result["blocked"]:
        summary["transfer_drafts"] = [d["draft_id"] for d in result["transfer_drafts"]]
    else:
        summary["knowledge"] = {"version": result["knowledge"].get("version"),
                                "case_id": (result["knowledge"].get("case") or {}).get("case_id")}
        summary["status_history"] = [r["to_status"] for r in result["status_history"]]
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
