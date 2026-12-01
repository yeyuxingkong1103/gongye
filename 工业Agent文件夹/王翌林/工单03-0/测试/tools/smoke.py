#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""快速冒烟：只跑诊断链路，检查检索、图谱、SCADA、置信度与 Schema。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from indus_agent.context import build_context  # noqa: E402

if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "主起升汇川变频器跳红灯报04，设备启动不了"
    ctx = build_context()
    st = ctx.engine.diagnose(q, "SMOKE-001")
    p = st["result"]
    print(json.dumps({
        "top3": [{"doc": h["doc_id"], "section": h["section"], "score": h["score"]} for h in st["evidence"]],
        "fault_code": p["fault_classification"]["fault_code"],
        "fault_type": p["fault_classification"]["fault_type"],
        "root_cause": p["fault_classification"]["root_cause"],
        "confidence": p["confidence_score"],
        "strategy": p["dispatch"]["strategy"],
        "schema_valid": p["schema_valid"],
        "schema_errors": p["schema_errors"],
        "safety": p["safety_check"],
        "evidence": len(p["evidence_sources"]),
        "spares": [s["part_no"] for s in p["required_spares"]],
        "reranker": st["retrieval"]["reranker"]["status"],
        "graph": ctx.graph.fault_facts(p["fault_classification"]["fault_code"]),
    }, ensure_ascii=False, indent=2))
