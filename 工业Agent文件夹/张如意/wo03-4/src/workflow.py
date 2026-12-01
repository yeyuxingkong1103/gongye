"""工单03-4 编排层：诊断JSON → 工单 → ERP → EAM → 审核 → 知识飞轮。

全程确定性逻辑（无在线 LLM），所有外部系统均为 common.tools 的 MOCK。
"""
from __future__ import annotations

import json
import uuid

from common.config import MOCK, HISTORICAL_CASE, REAL_KB

import eam
import erp
import flywheel
import mcp
import review
from schema import (FIELDS, LOTO_STEPS, STATES, WORKORDER_META_FIELDS,
                    generate_workorder, idempotency_of, make_workorder_id,
                    validate_diagnosis, workorder_schema)
from security import require_permission
from storage import (ARTIFACTS, alerts, count_workorders, get_workorder,
                     insert_workorder, log_state_change, queue_put, state_logs)

SAMPLES = [
    {"q": "主起升变频器ERR04跳红灯，IGBT模块疑似损坏，如何生成工单并派工？",
     "expect": "六要素工单+ERP IGBT库存+资质派工+主管审批+状态流转"},
    {"q": "设备有点异常，信息不足，直接建单派工",
     "expect": "置信度0.71<0.75拦截建单；证据不足不得自动派工"},
    {"q": "快速熔断器库存为0，港口门机过流故障需要跨仓调拨",
     "expect": "缺件预警+调拨草稿+ERP异常阻断+未授权不扣库存"},
]

LOTO_ACTION = ("停电→验电→放电→挂接地线→挂牌上锁（电气安全红线第3条 LOTO 五步，"
               "MOCK 维修步骤）")


def build_diagnosis(idx: int = 0) -> dict:
    """模拟 03-3 输出的六要素 JSON（确定性，标注 MOCK）。"""
    conf = (0.8829, 0.7124, 0.8612)[idx % 3]
    part = ("SP-INV-IGBT-03", "SP-INV-IGBT-03", "SP-INV-FUSE-01")[idx % 3]
    qty = (1, 1, 2)[idx % 3]
    device = ("DP-CRANE-01", "DP-UNKNOWN-09", "DP-PORT-02")[idx % 3]
    ft = ("变频器加速运行过电流故障", "待确认", "变频器过流/熔断器故障")[idx % 3]
    code = ("ERR04", "UNKNOWN", "ERR04")[idx % 3]
    return {
        "fault_classification": {
            "device_id": device, "fault_type": ft, "fault_code": code,
            "root_cause": [{"candidate": "变频器加速过流，IGBT模块老化击穿（MOCK扩展案例）",
                            "status": "CANDIDATE", "data_status": MOCK}],
        },
        "confidence_score": conf,
        "evidence_sources": [
            {"source": "制度文件/电气安全红线十条.md#第3条", "section": "第3条",
             "data_status": REAL_KB, "source_type": "KNOWLEDGE", "value": "LOTO五步"},
            {"source": "故障库/50个故障案例库.md#案例20", "section": "案例20",
             "data_status": HISTORICAL_CASE, "source_type": "KNOWLEDGE", "value": "变频器过流排查"},
            {"source": "Scada-LTS(MOCK)/DP_INVERTER_01_TEMP", "section": "88℃",
             "data_status": MOCK, "source_type": "KNOWLEDGE", "metric": {"temp_c": 88}},
        ],
        "repair_steps_with_safety": [
            {"step_order": 1, "is_safety_warning": True, "action": LOTO_ACTION,
             "need_supervisor_approval": True},
            {"step_order": 2, "is_safety_warning": False,
             "action": "按规程检测直流母线与IGBT驱动波形（MOCK）",
             "need_supervisor_approval": False},
            {"step_order": 3, "is_safety_warning": False,
             "action": "更换确认损坏的部件并复核试运行（MOCK）",
             "need_supervisor_approval": True},
        ],
        "required_spares": [{"part_no": part, "quantity": qty,
                             "stock_status": "PENDING_CHECK", "data_status": MOCK}],
        "estimated_hours_and_level": {
            "estimated_hours": 2.5, "urgency_level": "P1",
            "assignee_skill_required": "高压电工持证+变频器维修（EAM MOCK）",
            "data_status": MOCK,
        },
    }


def create_workorder(diagnosis: dict, *, site_id: str = "East_China",
                     operator: str = "supervisor", session_id: str = "",
                     idempotency_key: str | None = None,
                     workorder_id: str | None = None) -> dict:
    """建单：权限 + 校验 + 幂等写入 + 队列 + 状态日志。"""
    perm = require_permission(operator, "create_workorder", site_id)
    if not perm["allowed"]:
        return {"ok": False, "reason": perm["reason"], "alert": perm["alert"]["kind"],
                "data_status": MOCK}
    idem = idempotency_key or idempotency_of(diagnosis, session_id)
    # 当日流水号由现有主数据条数推导，保证 WO-YYYYMMDD-NNN 唯一且可重试
    wid = workorder_id or make_workorder_id(seq=count_workorders() + 1)
    gen = generate_workorder(diagnosis, site_id=site_id, workorder_id=wid,
                             idempotency_key=idem, operator=operator)
    if not gen["ok"]:
        return {"ok": False, "reason": "DIAGNOSIS_BLOCKED",
                "blocked_reasons": gen["validation"]["blocked_reasons"],
                "validation": gen["validation"], "data_status": MOCK}
    wo = gen["workorder"]
    res = insert_workorder(wo)
    if res["created"]:
        log_state_change(wo["workorder_id"], None, "待创建", operator, "WORKORDER_CREATED",
                         {"idempotency_key": idem, "source": "wo03-3"})
        queue_put("dispatch:" + wo["workorder_id"],
                  {"workorder_id": wo["workorder_id"], "status": "待创建"}, ttl=300)
    return {"ok": True, "workorder": res["workorder"], "created": res["created"],
            "reason": res["reason"], "validation": gen["validation"], "data_status": MOCK}


def run_case(idx: int = 0, *, operator: str = "supervisor",
             expert: str = "admin", session_id: str = "") -> dict:
    """端到端单案例：建单 → ERP → EAM 派工审批 → 回填 → 专家审核。"""
    diagnosis = build_diagnosis(idx)
    created = create_workorder(diagnosis, operator=operator, session_id=session_id,
                               idempotency_key=f"case-{idx}-{session_id or 'analysis'}")
    if not created["ok"]:
        return {"ok": False, "stage": "workorder", "reason": created.get("reason"),
                "blocked_reasons": created.get("blocked_reasons", []),
                "validation": created.get("validation"), "data_status": MOCK}
    wid = created["workorder"]["workorder_id"]
    parts = [s["part_no"] for s in diagnosis["required_spares"]]
    inv = erp.query_spares_sync(parts, "East_China")
    out = {"ok": True, "workorder_id": wid, "created": created["created"],
           "six_elements": {k: created["workorder"][k] for k in FIELDS},
           "inventory": inv, "status": created["workorder"]["status"], "data_status": MOCK}

    if inv["blocked"]:
        out.update({"stage": "erp", "reason": "ERP_BLOCKED",
                    "note": "ERP 异常/缺件阻断自动派工，不假定库存充足"})
        return out

    prep = eam.prepare_dispatch(wid, operator)
    if not prep["ok"]:
        out.update({"stage": "prepare", "reason": prep["reason"]})
        return out
    appr = eam.approve_and_dispatch(wid, operator, decision="approved", inventory_ok=True)
    if not appr["ok"]:
        out.update({"stage": "approve", "reason": appr["reason"]})
        return out
    feedback = {
        "actual_fault": {"fault_type": created["workorder"]["fault_type"],
                         "confirmed_root_cause": "IGBT模块老化击穿（现场确认，MOCK）"},
        "repair_record": {"actual_steps": ["按LOTO完成安全隔离（MOCK）",
                                           "更换IGBT模块（MOCK）"],
                          "actual_spares": [{"part_no": parts[0], "quantity": 1}],
                          "actual_hours": 3.5, "trial_run_result": "试运行通过（MOCK）"},
        "technician_feedback": "维修完成，设备通过试运行（MOCK）",
        "photos": [], "test_reports": [],
    }
    sub = review.submit_repair_result(wid, feedback, "zhang")
    if not sub["ok"]:
        out.update({"stage": "repair", "reason": sub["reason"]})
        return out
    rev = review.expert_review(wid, expert, "通过", "现场记录与诊断一致，准予入库（MOCK）")
    out.update({"stage": "review", "review": rev, "status": get_workorder(wid)["status"],
                "root_cause_check": sub["root_cause_check"]})
    return out


def _write(name: str, obj: dict) -> None:
    (ARTIFACTS / f"wo03-4_{name}.json").write_text(
        json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def analysis() -> dict:
    """批量评测：3 样例 + 幂等 + 缺件 + 权限 + MCP 对比 + 飞轮 + 产物落盘。"""
    suffix = uuid.uuid4().hex[:8]  # 每次评测独立会话，避免命中持久化库中的旧工单
    sessions = [f"analysis-{i}-{suffix}" for i in range(3)]
    cases = [run_case(i, session_id=sessions[i]) for i in range(3)]
    validations = [validate_diagnosis(build_diagnosis(i)) for i in range(3)]
    created = [c for c in cases if c.get("ok")]
    blocked = [c for c in cases if not c.get("ok")]

    # 幂等复验：同一 case 再建一次，不得重复建单
    idem_retry = create_workorder(build_diagnosis(0), session_id=sessions[0],
                                  idempotency_key=f"case-0-{sessions[0]}")
    inv = erp.query_spares_sync(["SP-INV-IGBT-03", "SP-INV-FUSE-01"], "East_China")
    admin_deduct = erp.deduct_inventory("SP-INV-IGBT-03", 1, "admin", approved=True)
    viewer_deduct = erp.deduct_inventory("SP-INV-IGBT-03", 1, "viewer", approved=True)
    viewer_create = create_workorder(build_diagnosis(0), operator="viewer",
                                     session_id="unauth-analysis")

    fly = flywheel.publish(regression_pass=True)
    mcp_rep = mcp.analysis()
    logs = state_logs(limit=300)

    report = {
        "module": "wo03-4", "data_status": MOCK,
        "case_count": len(cases), "created_count": len(created),
        "blocked_count": len(blocked),
        "blocked_stages": [c.get("blocked_reasons") or c.get("reason") for c in blocked],
        "six_element_compliance_rate": round(
            sum(v["compliance_rate"] for v in validations) / len(validations), 4),
        "workorder_id_format": [c["workorder_id"] for c in created],
        "idempotency": {"retry_created": idem_retry["created"],
                        "retry_reason": idem_retry["reason"],
                        "same_workorder_id": idem_retry["workorder"]["workorder_id"]
                                             == created[0]["workorder_id"]},
        "inventory": {"concurrency": inv["concurrency"], "p95_ms": inv["p95_ms"],
                      "shortage_count": inv["shortage_count"], "blocked": inv["blocked"],
                      "items": inv["items"]},
        "dispatch": {"approvals": sum(1 for c in created if c.get("review", {}).get("ok")),
                     "state_machine": list(STATES),
                     "transition_event_count": len(logs)},
        "permission": {"admin_deduct_ok": admin_deduct["ok"],
                       "viewer_deduct_ok": viewer_deduct["ok"],
                       "viewer_deduct_reason": viewer_deduct["reason"],
                       "viewer_create_ok": viewer_create["ok"],
                       "viewer_create_reason": viewer_create["reason"],
                       "alert_count": len(alerts())},
        "mcp": mcp_rep["comparison"],
        "flywheel": flywheel.analysis(),
        "schema": workorder_schema(),
        "redlines": {
            "loto_steps": list(LOTO_STEPS),
            "low_confidence_threshold": 0.75,
            "erp_fallback_blocks_dispatch": True,
            "no_deduct_without_approval": True,
        },
    }
    _write("workorder", {"cases": cases, "samples": SAMPLES,
                         "validation": validations, "report": report})
    _write("inventory", inv)
    _write("dispatch", {"cases": cases, "logs": logs[:80]})
    _write("state", {"states": list(STATES), "state_logs": logs, "alerts": alerts()})
    _write("mcp", mcp_rep)
    with (ARTIFACTS / "wo03-4_trace.jsonl").open("a", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps({"trace_id": c.get("workorder_id", "blocked"),
                                "stages": [c.get("stage", "completed")],
                                "data_status": MOCK}, ensure_ascii=False) + "\n")
    return report


def chat_turn(query: str, session_id: str = "default") -> dict:
    """统一平台对话入口（同步确定性，无在线 LLM）。"""
    q = str(query)
    if any(k in q for k in ("工单", "建单", "生成", "六要素", "ERR04")):
        r = run_case(0, session_id="chat-" + session_id)
        if not r.get("ok"):
            return {"answer": f"建单被拦截：{r.get('blocked_reasons') or r.get('reason')}。",
                    "trace": {"module": "wo03-4", "stage": r.get("stage")}, "data": r}
        wo = r["workorder_id"]
        ans = (f"已生成标准工单 {wo}（WO-YYYYMMDD-NNN，幂等唯一键）。六要素齐全、合规率 1.0；"
               f"承接诊断置信度与证据来源，首步 LOTO 五步完整；"
               f"当前状态 {r['status']}。ERP/EAM/SCADA 均为 MOCK。")
        return {"answer": ans, "trace": {"module": "wo03-4", "workorder_id": wo},
                "data": r}
    if any(k in q for k in ("库存", "缺件", "调拨", "备件", "熔断")):
        inv = erp.query_spares_sync(["SP-INV-IGBT-03", "SP-INV-FUSE-01"], "East_China")
        fuse = next(i for i in inv["items"] if i["part_no"] == "SP-INV-FUSE-01")
        ans = (f"ERP（MOCK）本地库存：IGBT {inv['items'][0]['local_stock']}、"
               f"熔断器 {fuse['local_stock']}（安全线 {fuse['safety_stock']}）。"
               f"熔断器缺件预警={fuse['shortage_warning']}，已生成跨仓调拨草稿"
               f"（requiresApproval=true）。并发 {inv['concurrency']} 路，p95={inv['p95_ms']}ms；"
               f"未经授权不得扣减或正式调拨。")
        return {"answer": ans, "trace": {"module": "wo03-4", "source": "ERP(MOCK)"},
                "data": inv}
    if any(k in q for k in ("派工", "EAM", "审批", "资质", "越权")):
        r = run_case(0, session_id="chat-eam-" + session_id)
        rec = eam.recommend_technicians("高压电工持证", "East_China")
        ans = (f"EAM（MOCK）派工须经维修主管确认；未确认不得派工/扣减/调拨。"
               f"高压作业候选 {[c['id'] for c in rec['candidates']]}，"
               f"硬过滤排除 {rec['hard_filter']['excluded']}；"
               f"评分=0.4S+0.25E+0.2W+0.15L。状态机：{'→'.join(STATES)}。")
        return {"answer": ans, "trace": {"module": "wo03-4", "source": "EAM(MOCK)"},
                "data": {"recommendation": rec, "case": r}}
    if any(k in q for k in ("MCP", "工具", "动态发现", "准确率")):
        rep = mcp.tool_selection_comparison()
        ans = (f"MCP 工具 {rep['tool_count']} 个（写操作 {rep['write_tools_requiring_approval']} 个需审批）；"
               f"Tool Selection Accuracy 硬编码 {rep['hardcoded']['tool_selection_accuracy']} → "
               f"MCP {rep['mcp']['tool_selection_accuracy']}（+{rep['delta_selection_accuracy']}）。")
        return {"answer": ans, "trace": {"module": "wo03-4", "source": "MCP"}, "data": rep}
    if any(k in q for k in ("知识", "飞轮", "沉淀", "回滚", "快照")):
        a = flywheel.analysis()
        ans = (f"知识飞轮（MOCK）：当前版本 {a['current_version']}，案例 {a['case_count']} 条，"
               f"回滚 {a['rollback_count']} 次，异常队列 {a['exception_queue_size']} 条；"
               f"增量更新前建快照，版本关联 Commit，回归不过可 Rollback。")
        return {"answer": ans, "trace": {"module": "wo03-4", "source": "Flywheel"}, "data": a}
    return {
        "answer": ("我是工单03-4 智能工单与 ERP/EAM 闭环助手：可生成六要素工单（幂等）、"
                   "查 ERP 备件与缺件调拨、EAM 资质派工与主管审批、维修审核、"
                   "知识飞轮快照回滚、MCP 工具动态发现。所有外部系统为 MOCK。"),
        "trace": {"module": "wo03-4", "source": "overview"},
        "data": {"samples": SAMPLES, "states": list(STATES)},
    }
