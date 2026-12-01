"""工单服务（工单03-4）：创建/查询/推进/知识沉淀数据飞轮。"""
from __future__ import annotations

import time

from industrial_diag.storage import get_doc_store
from industrial_diag.utils.hashing import sha256_hex
from industrial_diag.utils.logging import get_logger
from industrial_diag.workorder import state_machine
from industrial_diag.workorder.schema import (
    STATUS_CREATED,
    STATUS_DISPATCHED,
    WorkOrder,
)

logger = get_logger(__name__)

_COLLECTION = "workorders"


def _async(coro):
    import asyncio
    try:
        asyncio.get_event_loop()
        running = True
    except RuntimeError:
        running = False
    if running:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            return ex.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def create_from_diagnosis(query: str, diagnosis: dict | None, erp_stock: dict | None,
                          scada: dict | None, session_id: str | None = None,
                          needs_human: bool = False, high_risk: bool = False) -> WorkOrder:
    """从 Agent 诊断结果创建工单草稿并持久化。"""
    diag = diagnosis or {}
    fd = diag.get("故障诊断", {}) if isinstance(diag, dict) else {}
    ra = diag.get("根因分析", {}) if isinstance(diag, dict) else {}
    rp = diag.get("维修方案", {}) if isinstance(diag, dict) else {}
    spares = []
    for s in (diag.get("备件清单") or []):
        if isinstance(s, dict):
            part_no = s.get("备件编号")
            if part_no:
                stock_info = (erp_stock or {}).get(part_no, {}) if erp_stock else {}
                spares.append({"part_no": part_no, "name": s.get("备件名称", ""),
                               "stock": stock_info.get("stock"), "warehouse": stock_info.get("warehouse")})
    wo = WorkOrder(
        workorder_id=f"WO-{int(time.time())}-{sha256_hex(query)[:6]}",
        title=f"{fd.get('故障设备', '设备')} {fd.get('故障代码', '')} 故障维修工单",
        fault_description=query,
        fault_code=fd.get("故障代码"),
        device=fd.get("故障设备"),
        root_cause=(ra.get("根因假设") or [None])[0],
        diagnosis_confidence=fd.get("置信度"),
        repair_steps=rp.get("维修步骤") or [],
        spare_parts=spares,
        safety_loto_enforced=True,
        needs_human_review=needs_human,
        high_risk=high_risk,
        scada_alarm=(scada or {}).get("alarm_code") if isinstance(scada, dict) else None,
        source="agent_auto",
        status=STATUS_CREATED,
        expert_review={"required": state_machine.requires_expert_review(
            WorkOrder(workorder_id="x", title="x", diagnosis_confidence=fd.get("置信度"),
                      high_risk=high_risk)),
            "status": "pending", "reviewer": None, "comment": ""},
        session_id=session_id,
        query=query,
    )
    wo.timeline.append({"status": STATUS_CREATED, "at": wo.created_at, "by": "agent", "note": "Agent 自动生成"})
    persist(wo)
    logger.info("工单创建: %s device=%s code=%s", wo.workorder_id, wo.device, wo.fault_code)
    return wo


def persist(wo: WorkOrder) -> None:
    doc = wo.to_dict()
    doc["_id"] = wo.workorder_id
    try:
        _async(get_doc_store().insert_one(_COLLECTION, doc))
    except Exception as e:  # noqa: BLE001
        logger.warning("工单持久化失败: %s", e)


def get(workorder_id: str) -> WorkOrder | None:
    try:
        docs = _async(get_doc_store().find(_COLLECTION, {"_id": workorder_id}, 1))
    except Exception:  # noqa: BLE001
        return None
    if docs:
        return WorkOrder.from_dict(docs[0])
    return None


def advance_status(workorder_id: str, to_status: str, by: str = "system",
                   note: str = "") -> tuple[bool, str, WorkOrder | None]:
    wo = get(workorder_id)
    if not wo:
        return False, f"工单不存在: {workorder_id}", None
    # EAM 派工成功 → dispatched
    ok, reason = state_machine.advance(wo, to_status, by=by, note=note)
    if ok:
        persist(wo)
    return ok, reason, wo


def mark_dispatched(workorder_id: str, engineer: str, engineer_id: str,
                    area: str) -> tuple[bool, str, WorkOrder | None]:
    wo = get(workorder_id)
    if not wo:
        return False, f"工单不存在: {workorder_id}", None
    wo.engineer = engineer
    wo.engineer_id = engineer_id
    wo.area = area
    ok, reason = state_machine.advance(wo, STATUS_DISPATCHED, by="eam",
                                       note=f"派工给 {engineer}({area})")
    if ok:
        persist(wo)
    return ok, reason, wo


def sediment_knowledge(wo: WorkOrder, actual_root_cause: str | None = None,
                       actual_measure: str | None = None,
                       outcome: str = "resolved") -> str | None:
    """数据飞轮：完工归档后把真实处置沉淀为知识案例，供后续检索与 KB 增量。"""
    case = {
        "_id": sha256_hex(wo.workorder_id + (outcome or ""))[:24],
        "workorder_id": wo.workorder_id,
        "query": wo.query,
        "fault_code": wo.fault_code,
        "device": wo.device,
        "diagnosed_root_cause": wo.root_cause,
        "actual_root_cause": actual_root_cause or wo.root_cause,
        "actual_measure": actual_measure or (wo.repair_steps[0] if wo.repair_steps else ""),
        "outcome": outcome,
        "engineer": wo.engineer,
        "area": wo.area,
        "archived_at": wo.updated_at,
        "_ts": time.time(),
    }
    try:
        _async(get_doc_store().insert_one("knowledge_cases", case))
        logger.info("知识沉淀数据飞轮: wo=%s → knowledge_cases", wo.workorder_id)
        return case["_id"]
    except Exception as e:  # noqa: BLE001
        logger.warning("知识沉淀失败: %s", e)
        return None
