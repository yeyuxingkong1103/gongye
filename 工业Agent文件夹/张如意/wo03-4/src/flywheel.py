"""工业维修知识沉淀与数据飞轮（全 MOCK，向量库/图谱以字典快照降级）。

- 只取 status=已关闭 且 expert_review.status=APPROVED 的工单。
- 重复检测（Jaccard 词集）+ 字段完整性/证据校验。
- 增量更新前建快照；版本号关联 Commit SHA；回归不过可 Rollback。
- 失败（重复冲突/字段校验失败）进入异常队列并记录原因，不静默丢弃。
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy

from common.config import MOCK

from schema import now_iso
from storage import ARTIFACTS, list_workorders

CASES: list[dict] = []
VERSIONS: list[dict] = []
EXCEPTION_QUEUE: list[dict] = []


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]+", str(text)))


def extract_case(wo: dict) -> dict:
    rr = wo.get("repair_record") or {}
    af = rr.get("actual_fault", {}) or {}
    fc = wo.get("fault_classification", {}) or {}
    return {
        "case_id": "KB-" + wo["workorder_id"],
        "workorder_id": wo["workorder_id"],
        "device_id": wo.get("device_id"),
        "title": f"{wo.get('device_id')} {wo.get('fault_type')}",
        "phenomenon": af.get("fault_type") or wo.get("fault_type"),
        "fault_code": wo.get("fault_code"),
        "actual_root_cause": af.get("confirmed_root_cause", ""),
        "repair_measures": rr.get("actual_steps", []),
        "replaced_spares": rr.get("actual_spares", []),
        "preventive_measures": rr.get("preventive_measures", ["按点检表复核运行参数"]),
        "evidence_sources": wo.get("knowledge_sources", []),
        "root_cause_mismatch": (wo.get("root_cause_check") or {}).get("root_cause_mismatch", False),
        "source_type": "MEMORY",
        "data_status": MOCK,
        "created_at": now_iso(),
    }


def validate_case(case: dict) -> dict:
    required = ("case_id", "phenomenon", "fault_code", "actual_root_cause", "repair_measures")
    miss = [k for k in required if not case.get(k)]
    ev = case.get("evidence_sources") or []
    if not ev:
        miss.append("evidence_sources")
    return {"ok": not miss, "missing": miss, "note": "字段完整性与证据校验（分母=6）"}


def duplicate_check(case: dict, cases: list[dict] | None = None, threshold: float = 0.85) -> dict:
    pool = CASES if cases is None else cases
    tokens = _tokens(" ".join([case.get("phenomenon", ""), case.get("actual_root_cause", ""),
                               " ".join(map(str, case.get("repair_measures", [])))]))
    best, best_id = 0.0, None
    for c in pool:
        other = _tokens(" ".join([c.get("phenomenon", ""), c.get("actual_root_cause", ""),
                                  " ".join(map(str, c.get("repair_measures", [])))]))
        union = tokens | other
        score = round(len(tokens & other) / len(union), 4) if union else 0.0
        if score > best:
            best, best_id = score, c.get("case_id")
    return {"duplicate": best >= threshold, "best_score": best, "best_case_id": best_id,
            "threshold": threshold}


def eligible_workorders() -> list[dict]:
    return [w for w in list_workorders()
            if w.get("status") == "已关闭"
            and (w.get("expert_review") or {}).get("status") == "APPROVED"]


def publish(*, regression_pass: bool = True, commit_sha: str | None = None,
            workorders: list[dict] | None = None) -> dict:
    """审核通过工单 → 新案例；增量前建快照；回归失败回滚。"""
    src = eligible_workorders() if workorders is None else workorders
    before = deepcopy(CASES)
    version = f"v{len(VERSIONS) + 1}"
    commit = commit_sha or "mock-" + hashlib.sha1(
        (version + "|".join(w["workorder_id"] for w in src)).encode("utf-8")
    ).hexdigest()[:12]

    new_cases, failures = [], []
    for wo in src:
        case = extract_case(wo)
        vc = validate_case(case)
        dup = duplicate_check(case, CASES + new_cases)
        if not vc["ok"]:
            failures.append({"case_id": case["case_id"], "reason": "FIELD_INVALID",
                             "missing": vc["missing"]})
        elif dup["duplicate"]:
            failures.append({"case_id": case["case_id"], "reason": "DUPLICATE_CONFLICT",
                             "best_score": dup["best_score"], "best_case_id": dup["best_case_id"]})
        else:
            case["version"] = version
            case["commit"] = commit
            new_cases.append(case)

    if regression_pass and new_cases:
        CASES.extend(new_cases)
        rolled_back = False
    else:
        CASES[:] = before  # 回归不过 / 无新增 → 回滚至快照
        rolled_back = bool(new_cases)
        for c in new_cases:
            failures.append({"case_id": c["case_id"], "reason": "REGRESSION_FAILED"})

    for f in failures:
        EXCEPTION_QUEUE.append({"version": version, "commit": commit, "at": now_iso(), **f})

    rec = {
        "version": version, "commit_sha": commit, "regression_pass": regression_pass,
        "eligible_count": len(src), "published": 0 if rolled_back else len(new_cases),
        "snapshot": before, "snapshot_count": len(before), "case_count_after": len(CASES),
        "rolled_back": rolled_back, "failures": failures,
        "exception_queue_size": len(EXCEPTION_QUEUE),
        "regression": {"suite": "wo03-4 knowledge regression (MOCK)",
                       "pass": regression_pass, "denominator": max(1, len(new_cases))},
        "data_status": MOCK, "updated_at": now_iso(),
    }
    VERSIONS.append(rec)
    _save_artifact()
    return rec


def rollback(version: str | None = None) -> dict:
    if not VERSIONS:
        return {"ok": False, "reason": "NO_VERSION"}
    target = next((v for v in reversed(VERSIONS) if v["version"] == version), None) if version else VERSIONS[-1]
    if not target:
        return {"ok": False, "reason": "VERSION_NOT_FOUND"}
    CASES[:] = deepcopy(target["snapshot"])
    target["rolled_back"] = True
    rec = {"ok": True, "version": target["version"], "commit_sha": target["commit_sha"],
           "case_count_after": len(CASES), "data_status": MOCK, "at": now_iso()}
    _save_artifact()
    return rec


def _save_artifact() -> None:
    payload = {
        "cases": CASES, "versions": VERSIONS, "exception_queue": EXCEPTION_QUEUE,
        "backend": "dict快照 → Milvus/Qdrant+Neo4j 降级",
        "data_status": MOCK,
    }
    (ARTIFACTS / "wo03-4_flywheel.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def analysis() -> dict:
    return {
        "case_count": len(CASES), "version_count": len(VERSIONS),
        "current_version": VERSIONS[-1]["version"] if VERSIONS else None,
        "current_commit": VERSIONS[-1]["commit_sha"] if VERSIONS else None,
        "rollback_count": sum(1 for v in VERSIONS if v["rolled_back"]),
        "exception_queue_size": len(EXCEPTION_QUEUE),
        "backend": "dict快照（无 Milvus/Qdrant/Neo4j 服务）",
        "data_status": MOCK,
    }
