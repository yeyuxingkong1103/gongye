# -*- coding: utf-8 -*-
"""测试辅助：把工单推进到指定阶段。"""
from __future__ import annotations

import asyncio

from wo034.common.rbac import Actor


def run_coro(coro):
    """在同步测试中执行协程；若已处于事件循环则切线程，避免 RuntimeError。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def create_workorder(runtime, actor, diagnosis, site_id="华东") -> dict:
    return runtime.workorders.create_from_diagnosis(diagnosis, actor, site_id=site_id)


def prepare_until_approval(runtime, actor, diagnosis) -> dict:
    """建单 -> ERP 回填 -> 生成派工推荐与待审批单。"""
    created = create_workorder(runtime, actor, diagnosis)
    workorder_id = created["workorder"]["workorder_id"]
    spare = run_coro(runtime.erp_tool.query_for_workorder(
        runtime.store.mysql.get(workorder_id), actor.user_id))
    runtime.workorders.fill_spare_result(workorder_id, spare["results"],
                                         spare["transfer_drafts"], actor)
    recommend = runtime.dispatch.recommend(workorder_id, actor)
    return {"workorder_id": workorder_id, "created": created, "spare": spare,
            "recommend": recommend}


def prepare_dispatched(runtime, actor, diagnosis, technician_id="T-1003") -> dict:
    """推进到「已派工」。"""
    data = prepare_until_approval(runtime, actor, diagnosis)
    dispatched = runtime.dispatch.approve_and_dispatch(
        data["workorder_id"], data["recommend"]["approval"]["approval_id"],
        actor, technician_id, "测试派工")
    data.update({"dispatched": dispatched,
                 "approval_id": data["recommend"]["approval"]["approval_id"]})
    return data


def prepare_in_repair(runtime, actor, diagnosis, technician_id="T-1003") -> dict:
    """推进到「维修中」。"""
    data = prepare_dispatched(runtime, actor, diagnosis, technician_id)
    technician = Actor(technician_id, "技师", "technician", "华东",
                       ["高压电工证", "高处作业证"])
    runtime.workorders.start_repair(data["workorder_id"], technician)
    data["technician"] = technician
    return data


def build_feedback(workorder, root_cause=None, steps=None) -> dict:
    payload = workorder.get("payload") or workorder
    fc = payload.get("fault_classification") or {}
    root = root_cause or (fc.get("root_cause") or [{}])[0].get("candidate")
    spares = [{"part_no": s["part_no"], "part_name": s.get("part_name", ""),
               "quantity": 1} for s in payload.get("required_spares") or []]
    return {
        "workorder_id": payload.get("workorder_id"),
        "actual_fault": {"fault_type": fc.get("fault_type", "设备异常"),
                         "confirmed_root_cause": root},
        "repair_record": {
            "actual_steps": (steps if steps is not None else
                             ["执行 LOTO 停电挂牌", "拆检并更换故障模块",
                              "恢复送电并带载试运行"]),
            "actual_spares": spares,
            "actual_hours": 3.2,
        },
        "photos": ["data/uploads/err04_01.jpg"],
        "report_files": ["data/uploads/err04_report.pdf"],
        "trial_run_result": "带载运行 15 分钟正常，电流 28A",
        "technician_feedback": "维修完成，设备运行正常",
        "expert_review": {"status": "PENDING", "reviewer": None},
    }
