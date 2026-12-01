"""工单03-0 路径与只读产物装载器。

硬约束：本工单只写自己的 wo03-0/data/artifacts；
对四个子工单的 JSON 产物一律只读，不调用会回写子工单目录的函数。
"""
from __future__ import annotations

import json
from pathlib import Path

WO = Path(__file__).resolve().parent.parent
DELIVERY = WO.parent
DATA = WO / "data"
ARTIFACTS = DATA / "artifacts"
for _d in (DATA, ARTIFACTS):
    _d.mkdir(parents=True, exist_ok=True)

# 子工单产物（相对 delivery 根）——只读
SUB_ARTIFACTS = {
    "inv": "wo03-1/data/artifacts/wo03-1_inventory.json",
    "chunks": "wo03-1/data/artifacts/wo03-1_chunk_compare.json",
    "entities": "wo03-1/data/artifacts/wo03-1_entities.json",
    "graph": "wo03-1/data/artifacts/wo03-1_graph_stats.json",
    "retrieval": "wo03-2/data/artifacts/wo03-2_analysis.json",
    "retrieval_compare": "wo03-2/data/artifacts/wo03-2_compare.json",
    "diagnosis": "wo03-3/data/artifacts/wo03-3_diagnosis.json",
    "confidence": "wo03-3/data/artifacts/wo03-3_confidence.json",
    # 低置信验收基准：由 wo03-3 在低置信分支单独写，高置信演示不会覆盖。
    "confidence_low": "wo03-3/data/artifacts/wo03-3_confidence_low.json",
    "diagnosis_low": "wo03-3/data/artifacts/wo03-3_diagnosis_low.json",
    "safety": "wo03-3/data/artifacts/wo03-3_safety.json",
    "cost": "wo03-3/data/artifacts/wo03-3_cost.json",
    "workorder": "wo03-4/data/artifacts/wo03-4_workorder.json",
    "inventory": "wo03-4/data/artifacts/wo03-4_inventory.json",
    "state": "wo03-4/data/artifacts/wo03-4_state.json",
    "flywheel": "wo03-4/data/artifacts/wo03-4_flywheel.json",
}


def artifact_path(key: str) -> Path:
    return DELIVERY / SUB_ARTIFACTS[key]


def load(key: str) -> dict:
    """只读装载；产物缺失返回空字典，由上层标降级，绝不伪造数值。"""
    p = artifact_path(key)
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def load_all() -> dict[str, dict]:
    return {k: load(k) for k in SUB_ARTIFACTS}


def read_lines(key: str) -> list[str]:
    """读取 trace jsonl（只读取，不写入子工单）。"""
    rel = {
        "trace_wo03-3": "wo03-3/data/artifacts/wo03-3_trace.jsonl",
        "trace_wo03-4": "wo03-4/data/artifacts/wo03-4_trace.jsonl",
    }[key]
    p = DELIVERY / rel
    try:
        return [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return []


def write_artifact(name: str, obj: dict) -> Path:
    """唯一允许的落盘出口：只写 wo03-0/data/artifacts。"""
    p = ARTIFACTS / name
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
