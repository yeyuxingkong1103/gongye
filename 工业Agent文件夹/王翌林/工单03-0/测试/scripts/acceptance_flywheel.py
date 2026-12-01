# -*- coding: utf-8 -*-
"""知识飞轮批量验收：20 个已审核工单的沉淀成功率。"""
from __future__ import annotations

import copy


def run_flywheel_batch(runner, total: int = 20):
    base = copy.deepcopy(runner.e2e["diagnosis"])
    promoted, rows = 0, []
    for i in range(total):
        d = copy.deepcopy(base)
        d["session_id"] = f"S-ACC-FW-{runner.stamp}-{i}"
        d["trace_id"] = d["session_id"]
        # 每轮验收使用带批次的唯一案例内容，避免与本机历史沉淀案例被判重
        tag = f"{runner.stamp}-{i:02d}"
        d["fault_classification"]["fault_type"] = f"验收沉淀故障{tag}"
        d["fault_classification"]["fault_code"] = ["ERR04", "OC", "SF", "BF", "ERR02"][i % 5]
        d["fault_classification"]["root_cause"] = f"验收{tag}号根因：IGBT模块击穿分支{i}"
        d["fault_classification"]["root_cause_candidates"] = [
            {"candidate": d["fault_classification"]["root_cause"], "status": "已确认", "support": "专家"}]
        d["confidence_score"] = 0.9
        d["dispatch"]["strategy"] = "auto"
        wo = runner.ctx.flow.wo.create_workorder(d, "technician")
        if not wo.get("workorder_id"):
            continue
        runner.ctx.flow.wo.recommend_dispatch(wo["workorder_id"], runner.ctx.flow.dispatcher)
        wo = runner.ctx.flow.wo.get(wo["workorder_id"])
        rec = (wo.get("assignment") or {}).get("recommendations") or []
        if not rec:
            continue
        runner.ctx.flow.wo.approve_and_assign(wo["workorder_id"], "王主管", rec[0]["technician_id"], "supervisor")
        runner.ctx.flow.wo.transition(wo["workorder_id"], "IN_PROGRESS", rec[0]["technician_id"], "technician", "开始维修")
        fb = {
            "workorder_id": wo["workorder_id"],
            "actual_fault": {"fault_type": d["fault_classification"]["fault_type"],
                             "confirmed_root_cause": f"IGBT模块击穿分支{i}（{tag}专家确认）"},
            "repair_record": {"actual_steps": ["LOTO 隔离", "更换IGBT模块", "带载试运行"],
                              "actual_spares": [{"part_no": "SP-INV-IGBT-03", "quantity": 1}],
                              "actual_hours": 2.0, "test_run_result": "试运行正常"},
            "technician_feedback": "完成",
        }
        runner.ctx.flow.feedback.submit(wo["workorder_id"], fb, rec[0]["technician_id"])
        runner.ctx.flow.feedback.expert_review(wo["workorder_id"], "李专家", "APPROVE", "审核通过")
        r = runner.ctx.flow.flywheel.promote(wo["workorder_id"])
        promoted += int(r["status"] == "PROMOTED")
        rows.append({"workorder_id": wo["workorder_id"], "status": r["status"]})
    return promoted, rows
