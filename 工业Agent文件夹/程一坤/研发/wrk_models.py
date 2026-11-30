# -*- coding: utf-8 -*-
"""标准化工单 Schema、状态机与幂等存储

分层存储映射（本地 JSON 落盘 = 生产环境对应关系，见设计文档）：
  workorders.json → MySQL 工单主数据（唯一键 workorder_id，幂等）
  wo_queue.json → Redis 派工任务队列（并发派工 + 幂等）
  wo_logs.jsonl → MongoDB 全文/状态变更日志（变更前后值+操作人+时间）
状态机（显式转移表）：DRAFT → PENDING_APPROVAL → DISPATCHED → IN_REPAIR →
                     PENDING_REVIEW → CLOSED（非法转移一律拒绝并留痕）。
"""
import json
import os
import re
import time
import uuid

sys_dir = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(sys_dir, "data")
WO_PATH = os.path.join(DATA_DIR, "workorders.json") # 主数据（MySQL 映射）
QUEUE_PATH = os.path.join(DATA_DIR, "wo_queue.json") # 派工队列（Redis 映射）
LOG_PATH = os.path.join(DATA_DIR, "wo_logs.jsonl") # 变更日志（MongoDB 映射）

# 工单状态机：合法转移表（其余全部拒绝）
TRANSITIONS = {
    "DRAFT": {"PENDING_APPROVAL"},
    "PENDING_APPROVAL": {"DISPATCHED", "CANCELLED"},
    "DISPATCHED": {"IN_REPAIR", "CANCELLED"},
    "IN_REPAIR": {"PENDING_REVIEW"},
    "PENDING_REVIEW": {"CLOSED", "IN_REPAIR"}, # 审核退回可回维修中
    "CLOSED": set(), "CANCELLED": set(),
}


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _load(path, default):
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    return default


def _save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def gen_wo_id(site="EC"):
    """工单编号：WO-<日期>-<序号>（同日自增，重试幂等由外部唯一键保证）"""
    wos = _load(WO_PATH, {})
    seq = len([k for k in wos if k.startswith(f"WO-{time.strftime('%Y%m%d')}")]) + 1
    return f"WO-{time.strftime('%Y%m%d')}-{seq:03d}"


def validate_schema(wo):
    """工单必填字段与类型校验（六要素对齐诊断 JSON）"""
    required = {"workorder_id": str, "device_id": str, "site_id": str, "fault_type": str,
                "confidence": (int, float), "evidence": list, "repair_steps": list,
                "required_spares": list, "estimated_hours": (int, float),
                "urgency_level": str, "assignee_skill_required": str}
    missing = [k for k, t in required.items() if k not in wo or not isinstance(wo[k], t)]
    return {"ok": not missing, "missing": missing}


def build_from_diagnosis(diag, site_id="East_China"):
    """诊断 JSON → 标准工单（字段映射 + 证据/安全步骤自动承接）"""
    fc = diag.get("fault_classification", {})
    est = diag.get("estimated_hours_and_level", {})
    return {"workorder_id": gen_wo_id(), "device_id": fc.get("device_id", "UNKNOWN"),
            "site_id": site_id, "fault_type": fc.get("fault_type", ""),
            "fault_code": (fc.get("fault_code") or [""])[0],
            "confidence": diag.get("confidence_score", 0),
            "evidence": diag.get("evidence_sources", []), # 证据链承接（可追溯性）
            "repair_steps": diag.get("repair_steps_with_safety", []),
            "required_spares": diag.get("required_spares", []),
            "estimated_hours": est.get("estimated_hours", 2.0),
            "urgency_level": est.get("urgency_level", "P2"),
            "assignee_skill_required": est.get("assignee_skill_required", "低压电工证"),
            "status": "DRAFT", "created_at": _now(), "updated_at": _now(),
            "diagnosis_session": diag.get("review_status", "")}


def create(wo):
    """创建工单（幂等：同 ID 重试不重复建单）+ 拦截不合格工单
    置信度<0.75 仅在"人工审核已放行"(human_approved=True) 时允许创建"""
    checks = []
    if wo.get("confidence", 1.0) < 0.75 and not wo.get("human_approved"):
        checks.append("置信度<0.75 且未经人工审核放行")
    if not wo.get("evidence"):
        checks.append("证据缺失")
    if not validate_schema(wo)["ok"]:
        checks.append(f"Schema 校验失败: {validate_schema(wo)['missing']}")
    if checks:
        return {"ok": False, "blocked": checks} # 拦截并说明原因（工单指定第 11 条）
    wos = _load(WO_PATH, {})
    wid = wo["workorder_id"]
    if wid in wos:
        return {"ok": True, "wo_id": wid, "idempotent": True} # 幂等命中：重试不重复建单
    wos[wid] = wo
    _save(WO_PATH, wos)
    _log(wid, None, "DRAFT", "system", "创建工单")
    return {"ok": True, "wo_id": wid, "idempotent": False}


def transition(wid, target, operator, note=""):
    """状态流转：校验合法性 → 写回主数据 + 变更日志（前后值/操作人/时间）"""
    wos = _load(WO_PATH, {})
    if wid not in wos:
        return {"ok": False, "error": "工单不存在"}
    cur = wos[wid]["status"]
    if target not in TRANSITIONS.get(cur, set()):
        _log(wid, cur, target, operator, f"非法转移被拒绝: {note}")
        return {"ok": False, "error": f"非法状态转移 {cur}→{target}"}
    wos[wid]["status"] = target
    wos[wid]["updated_at"] = _now()
    _save(WO_PATH, wos)
    _log(wid, cur, target, operator, note)
    return {"ok": True, "wo_id": wid, "from": cur, "to": target}


def enqueue(wid, payload):
    """派工任务入队（Redis 队列映射；同工单重复入队去重=队列幂等）"""
    q = _load(QUEUE_PATH, [])
    if any(x["wo_id"] == wid for x in q):
        return {"ok": True, "queued": False, "note": "队列幂等：已存在"}
    q.append({"wo_id": wid, "payload": payload, "ts": _now()})
    _save(QUEUE_PATH, q)
    return {"ok": True, "queued": True}


def _log(wid, before, after, operator, note):
    """状态变更日志（谁/何时/前值/后值/备注 → MongoDB 映射）"""
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({"wo_id": wid, "before": before, "after": after,
                            "operator": operator, "note": note, "time": _now()},
                           ensure_ascii=False) + "\n")


def get(wid):
    return _load(WO_PATH, {}).get(wid)


def logs(wid):
    return [json.loads(l) for l in open(LOG_PATH, encoding="utf-8")
            if json.loads(l)["wo_id"] == wid] if os.path.exists(LOG_PATH) else []


if __name__ == "__main__":
    # 冒烟：建单 → 幂等重试 → 非法转移拒绝 → 合法流转
    demo_wo = build_from_diagnosis({"fault_classification": {"device_id": "EQ-PORT-CRANE-03",
                                    "fault_type": "变频器过流", "fault_code": ["ERR04"]},
                                    "confidence_score": 0.85, "evidence_sources": [{"source": "案例库"}],
                                    "repair_steps_with_safety": [{"action": "停电验电"}],
                                    "required_spares": [], "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1"}})
    r1 = create(demo_wo)
    r2 = create(demo_wo) # 同 ID 重试 → 幂等
    bad = transition(r1["wo_id"], "CLOSED", "tester") # DRAFT→CLOSED 非法
    good = transition(r1["wo_id"], "PENDING_APPROVAL", "tester")
    print(json.dumps({"create": r1, "retry": r2, "illegal": bad, "legal": good}, ensure_ascii=False, indent=1))
