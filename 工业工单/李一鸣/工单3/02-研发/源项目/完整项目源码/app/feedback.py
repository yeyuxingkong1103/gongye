from __future__ import annotations

import hashlib
import json
import re
import shutil

from app import core


def redact(value):
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if re.search(r"(?i)password|token|api_key|secret", key) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已脱敏]", value)
        text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已脱敏]", text)
        return re.sub(r"(?i)(password|token|api_key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return value


@core.serialized
def transition(workorder_id, action, profile, payload):
    rows = core.read_jsonl(core.RUNTIME / "workorders.jsonl")
    row = next((r for r in rows if r["workorder_id"] == workorder_id), None)
    if not row:
        raise KeyError("工单不存在")
    if row["site_id"] != profile["site_id"]:
        raise PermissionError("禁止跨基地操作")
    before = row["status"]
    actor = profile["username"]
    role = profile["role"]
    if action in {"cancel", "edit"}:
        if before not in {"DRAFT", "PENDING_APPROVAL"} or role not in {
            "technician",
            "maintenance_supervisor",
        }:
            raise PermissionError("仅允许在审批前修改说明或取消")
        if action == "cancel":
            row["status"] = "CANCELLED"
        else:
            row["operator_note"] = str(payload.get("operator_note", ""))[:2000]
    elif action == "start":
        if before != "DISPATCHED_SIMULATED" or role not in {"technician", "maintenance_supervisor"}:
            raise PermissionError("工单未派发或角色不符")
        row["status"] = "IN_PROGRESS"
    elif action == "feedback":
        if before != "IN_PROGRESS" or role not in {"technician", "maintenance_supervisor"}:
            raise PermissionError("仅维修中工单可回填")
        required = ("confirmed_root_cause", "actual_steps", "actual_hours", "trial_result")
        if any(payload.get(key) in (None, "", []) for key in required):
            raise ValueError("回填必填字段：" + ",".join(required))
        if not isinstance(payload["actual_hours"], (int, float)) or payload["actual_hours"] < 0:
            raise ValueError("实际工时必须是非负数")
        row["feedback"] = redact(payload)
        row["status"] = "PENDING_REVIEW"
    elif action == "review":
        if role != "expert_reviewer" or before != "PENDING_REVIEW":
            raise PermissionError("仅专家可审核待审核工单")
        if payload.get("decision") not in {"approve", "return", "reject"}:
            raise ValueError("decision必须为approve/return/reject")
        row["expert_review"] = {
            "reviewer": actor,
            "at": core.utc_now(),
            "decision": payload["decision"],
            "note": payload.get("note", ""),
        }
        row["status"] = "CLOSED" if payload["decision"] == "approve" else "IN_PROGRESS"
        if payload["decision"] == "approve":
            from app import memory

            memory.remember(
                "long_term",
                row["site_id"] + "/" + str(row["fault_classification"]["device_id"]),
                None,
                {
                    "confirmed_root_cause": row["feedback"]["confirmed_root_cause"],
                    "publish_status": "PENDING_REGRESSION",
                    "data_status": "MOCK",
                },
                row["workorder_id"],
                86400 * 365,
            )
            digest = hashlib.sha256(
                json.dumps(row["feedback"], sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
            existing = core.read_jsonl(core.RUNTIME / "knowledge_candidates.jsonl")
            if not any(item.get("content_hash") == digest for item in existing):
                candidate = {
                    "candidate_id": "CASE-" + digest[:16],
                    "content_hash": digest,
                    "source_workorder_id": row["workorder_id"],
                    "source_trace_id": row["diagnosis_trace_id"],
                    "expert_review": row["expert_review"],
                    "feedback": row["feedback"],
                    "publish_status": "PENDING_REGRESSION",
                    "data_status": "MOCK",
                    "created_at": core.utc_now(),
                }
                core.append_jsonl(core.RUNTIME / "knowledge_candidates.jsonl", candidate)
                snap = core.RUNTIME / "knowledge_snapshots" / candidate["candidate_id"]
                snap.mkdir(parents=True, exist_ok=True)
                for source in core.DERIVED.glob("*"):
                    if source.is_file():
                        shutil.copy2(source, snap / source.name)
    else:
        raise ValueError("未知状态动作")
    row.setdefault("event_log", []).append(
        {
            "from": before,
            "to": row["status"],
            "actor": actor,
            "role": role,
            "at": core.utc_now(),
            "action": action,
        }
    )
    path = core.RUNTIME / "workorders.jsonl"
    temp = path.with_suffix(".tmp")
    temp.write_text("".join(json.dumps(item, ensure_ascii=False) + "\n" for item in rows), encoding="utf-8")
    temp.replace(path)
    core.append_jsonl(
        core.RUNTIME / "workorder_events.jsonl", {"workorder_id": workorder_id, **row["event_log"][-1]}
    )
    return row
