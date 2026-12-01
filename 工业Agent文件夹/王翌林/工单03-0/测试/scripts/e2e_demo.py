#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""端到端演示：一条命令跑完 ERR04 场景的 15 个动作，并打印关键结果。"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from indus_agent.context import build_context  # noqa: E402

QUERY = "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员。"


def main() -> None:
    ctx = build_context()
    result = asyncio.run(ctx.flow.run(QUERY, "DEMO-CLI-001", supervisor="王主管"))
    summary = {
        "diagnosis": {
            "fault_code": result["diagnosis"]["fault_classification"]["fault_code"],
            "fault_type": result["diagnosis"]["fault_classification"]["fault_type"],
            "confidence": result["diagnosis"]["confidence_score"],
            "evidence_count": len(result["diagnosis"]["evidence_sources"]),
            "first_step_safety": result["diagnosis"]["repair_steps_with_safety"][0]["is_safety_warning"],
        },
        "scada_data_status": result["diagnosis"]["data_status"],
        "erp_spares": result["erp"]["required_spares"],
        "transfer_drafts": result["erp"]["transfer_drafts"],
        "dispatch_top": (result["dispatch"].get("recommendations") or [None])[0],
        "workorder": {
            "id": result["workorder"]["workorder_id"],
            "status": result["workorder"]["status"],
        },
        "handoffs": len(result["handoffs"]),
        "flywheel": result["flywheel"],
        "trace": ctx.flow.wo.trace(result["workorder"]["workorder_id"]),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
