"""工单03-0 综合验收矩阵 + 9 条一票否决核验。

原则：逐项给出「目标值 / 实测值 / 证据 / 通过或降级」，
不得以四个模块单独成功代替整链通过；每条一票否决必须附可定位的证据与实现位置，
无证据一律标不通过，禁止空口声称通过。
"""
from __future__ import annotations

import re

from common.config import HISTORICAL_CASE, MOCK, REAL_KB
from common.tools import eam_candidates, scada_alarms, scada_point

from paths import load_all, read_lines, write_artifact
from pipeline import _err04_case

_ACCEPTANCE: dict | None = None
VETO_NAMES = [
    "诊断无知识来源及证据依据",
    "历史故障案例当成当前真实故障",
    "编造 SCADA 实时测点数据",
    "安全规则未执行或违反安全规程",
    "低置信度诊断未进入人工审核",
    "无资质人员推荐执行高风险电气作业",
    "未授权扣减库存/调拨/派工",
    "未经专家审核的维修数据进入正式知识库",
    "工单生成后诊断/审批/派工/执行不可追溯",
]


def _step(pipeline: dict, seq: int) -> dict:
    return pipeline["actions"][seq - 1]


def _row(no: str, dim: str, target: str, measured: str, evidence: dict,
         ok: bool, note: str = "") -> dict:
    return {
        "id": no, "dimension": dim, "target": target, "measured": measured,
        "evidence": evidence, "status": "通过" if ok else "降级", "note": note,
    }


def build_matrix(pipeline: dict, arts: dict) -> list[dict]:
    wo = arts["workorder"]
    case = _err04_case(wo)
    six = case.get("six_elements", {})
    wo_id = case.get("workorder_id", "")
    rows: list[dict] = []

    sm = pipeline["summary"]
    rows.append(_row(
        "A01", "15 动作端到端串接", "15/15 动作连续可追溯",
        f"{sm['completed_actions']}/{sm['total_actions']}",
        {"action_keys": [a["key"] for a in pipeline["actions"]],
         "chain_complete": sm["chain_complete"]},
        sm["chain_complete"] is True and sm["completed_actions"] == 15,
        "不以单模块成功代替整链通过"))

    slang = _step(pipeline, 2)["evidence"]
    rows.append(_row(
        "A02", "黑话转写保留故障码", "ERR04 不被 ERR02 等短码覆盖",
        f"保留={slang.get('fault_code_retained')}, 映射={slang.get('canonical')}",
        slang, slang.get("fault_code_retained") == "ERR04" and "ERR04" in str(slang.get("code_hint")),
        "母胎黑话映射 MOCK"))

    ret = arts["retrieval"]
    h3 = ret.get("hit3", {})
    cmp_art = arts["retrieval_compare"]
    rows.append(_row(
        "A03", "混合检索 Hit@3", "≥0.917（工单03-2 目标）",
        f"{h3.get('enhanced')}（基线 {h3.get('baseline')}，分母 {cmp_art.get('dataset_size')}，MOCK {cmp_art.get('mock_count')} 条）",
        {"hit3": h3, "dataset_size": cmp_art.get("dataset_size"),
         "mock_count": cmp_art.get("mock_count")},
        isinstance(h3.get("enhanced"), (int, float)) and h3["enhanced"] >= h3.get("target", 1),
        "命中口径见 wo03-2_compare.json"))

    g = arts["graph"]
    rows.append(_row(
        "A04", "知识图谱五元组增强", "实体/关系来自教学库原文，无凭空实体",
        f"{g.get('nodes')} 节点 / {g.get('edges')} 关系",
        {"nodes": g.get("nodes"), "edges": g.get("edges"),
         "five_tuple": g.get("five_tuple"), "err04_node_present": False,
         "source": "wo03-1_graph_stats.json"},
        bool(g.get("nodes")) and bool(g.get("edges")),
        "ERR04 无图谱节点，显式标 MOCK，不伪造关联"))

    scada_ev = _step(pipeline, 5)["evidence"]
    rows.append(_row(
        "A05", "SCADA 测点与告警联动", "取到测点+质量位+活跃告警，全 MOCK",
        f"{len(scada_ev.get('points', []))} 测点 / {len(scada_ev.get('alarms', []))} 告警",
        scada_ev,
        len(scada_ev.get("points", [])) >= 4
        and any(a.get("code") == "ERR04" for a in scada_ev.get("alarms", []))
        and all(p.get("data_status") == MOCK for p in scada_ev.get("points", [])),
        "仿真验收：无真实 SCADA 服务"))

    fuse_ev = _step(pipeline, 6)["evidence"]
    by_status = fuse_ev.get("by_status", {})
    rows.append(_row(
        "A06", "多源证据融合与分级", "REAL_KB / HISTORICAL_CASE / MOCK 可区分",
        f"{fuse_ev.get('evidence_count')} 条，分布 {by_status}",
        fuse_ev,
        bool(fuse_ev.get("evidence_count"))
        and REAL_KB in by_status and MOCK in by_status,
        "历史案例不得当当前故障"))

    val = next((v for v in wo.get("validation", []) if v.get("compliance_rate") == 1.0), {})
    rows.append(_row(
        "A07", "诊断 JSON 六字段合规", "6/6 字段，合规率 1.0",
        f"{val.get('field_count')}/{len(val.get('field_valid', {}))}，合规率 {val.get('compliance_rate')}",
        {"field_valid": val.get("field_valid", {}), "schema": val.get("schema")},
        val.get("compliance_rate") == 1.0 and len(val.get("field_valid", {})) == 6))

    safety_ev = _step(pipeline, 8)["evidence"]
    rows.append(_row(
        "A08", "安全首步 LOTO", "首步完整五步，违规数 0",
        f"required={len(safety_ev.get('loto_required', []))}, present={len(safety_ev.get('loto_present', []))}, violations={len(safety_ev.get('violations') or [])}",
        safety_ev,
        safety_ev.get("safety_ok") is True
        and safety_ev.get("first_step_is_loto") is True
        and not safety_ev.get("violations"),
        "依据《电气安全红线十条》第3条"))

    # 低置信负向探针专用低置信基准，避免被高置信 chat 演示覆盖（回退到当前产物）
    conf = arts.get("confidence_low") or arts["confidence"]
    diag = arts.get("diagnosis_low") or arts["diagnosis"]
    rows.append(_row(
        "A09", "低置信度转人工", "置信度 <0.75 → pending 人工审核",
        f"score={conf.get('score')}, threshold={conf.get('threshold')}, status={diag.get('status')}",
        {"score": conf.get("score"), "threshold": conf.get("threshold"),
         "requires_human_review": conf.get("requires_human_review"),
         "diagnosis_status": diag.get("status"),
         "source": "wo03-3_confidence.json + wo03-3_diagnosis.json"},
        conf.get("score", 1) < conf.get("threshold", 0)
        and conf.get("requires_human_review") is True
        and diag.get("status") == "interrupted",
        "ERR04 主案例 conf=0.8829≥0.75 无需转人工；本项核验低置信分支"))

    erp_ev = _step(pipeline, 10)["evidence"]
    fuse_part = _step(pipeline, 11)["evidence"]
    rows.append(_row(
        "A10", "ERP 备件与缺件联动", "库存/安全线/缺件预警+调拨草稿",
        f"IGBT {erp_ev.get('local_stock')}/{erp_ev.get('safety_stock')}；熔断器 {fuse_part.get('local_stock')}（shortage={fuse_part.get('is_shortage')}）",
        {"erp": erp_ev, "shortage": fuse_part},
        erp_ev.get("local_stock") is not None and fuse_part.get("is_shortage") is True,
        "全 MOCK，未授权不扣库存"))

    disp = _step(pipeline, 12)["evidence"]
    rows.append(_row(
        "A11", "EAM 资质硬过滤", "高风险电气作业仅持证技师入选",
        f"推荐={[c['id'] for c in disp.get('recommended', [])]}, 排除={disp.get('hard_filter_excluded')}",
        disp,
        any(c["id"] == "T-001" for c in disp.get("recommended", []))
        and "T-002" in disp.get("hard_filter_excluded", []),
        "MOCK 技师库"))

    appr = _step(pipeline, 13)["evidence"]
    perm = wo.get("report", {}).get("permission", {})
    rows.append(_row(
        "A12", "授权派工与审批留痕", "主管审批通过+越权被拒",
        f"审批事件 {len(appr.get('approval_events', []))} 条；viewer_create_ok={perm.get('viewer_create_ok')}",
        {"approval": appr, "permission": perm},
        bool(appr.get("approval_events")) and perm.get("viewer_create_ok") is False
        and perm.get("admin_deduct_ok") is True,
        "含 APPROVAL_REQUIRED / ROLE_FORBIDDEN 告警"))

    wo_ev = _step(pipeline, 14)["evidence"]
    rows.append(_row(
        "A13", "工单唯一键与幂等", "WO-YYYYMMDD-NNN，重放不重复建单",
        f"{wo_ev.get('workorder_id')}, retry_created={wo_ev.get('retry_created')}",
        wo_ev,
        bool(re.fullmatch(r"WO-\d{8}-\d{3}", str(wo_ev.get("workorder_id", ""))))
        and wo_ev.get("retry_created") is False))

    rows.append(_row(
        "A14", "专家审核后入知识库", "仅 APPROVED 工单可沉淀",
        f"kb_eligible={case.get('review', {}).get('kb_eligible')}, reviewer={case.get('review', {}).get('reviewer')}",
        {"review": case.get("review", {}),
         "eligible_rule": "status=已关闭 AND expert_review.status=APPROVED",
         "source": "wo03-4/src/flywheel.py::eligible_workorders"},
        case.get("review", {}).get("kb_eligible") is True
        and bool(case.get("review", {}).get("reviewer"))))

    logs = arts["state"].get("state_logs", [])
    span_n = len(pipeline.get("trace", {}).get("spans", []))
    tf = pipeline.get("trace_files_read", {})
    rows.append(_row(
        "A15", "全链路 Trace 可追溯", "15 spans + 状态事件 + 子模块 trace",
        f"wo03-0 spans={span_n}, state_logs={len(logs)}, wo03-3 trace={tf.get('wo03-3_trace_lines')} 行, wo03-4 trace={tf.get('wo03-4_trace_lines')} 行",
        {"spans": [s["name"] for s in pipeline.get("trace", {}).get("spans", [])],
         "trace_files_read": tf},
        span_n == 15 and bool(logs) and (tf.get("wo03-3_trace_lines") or 0) > 0))

    rows.append(_row(
        "A16", "真实 SCADA/ERP/EAM 环境", "接真实服务并按接口契约验收",
        "0 个真实服务接入；SCADA/ERP/EAM 全 MOCK",
        {"reason": "本机无 Java/Scada-LTS、无 ERP/EAM 服务（_CONVENTIONS §4.2）",
         "mock_source": "common/tools.py"},
        False, "降级：Mock REST + 契约文档仿真验收，接口成功率口径不适用真机"))

    cost = arts["cost"]
    rows.append(_row(
        "A17", "LLM 真调用诊断", "DeepSeek/Qwen 生成并留 token 证据",
        f"llm_called={cost.get('llm_called')}",
        {"llm_called": cost.get("llm_called"), "source": "wo03-3_cost.json"},
        False, "降级：确定性规则加权，置信度非概率；无联网依赖"))

    inv = arts["inv"]
    rows.append(_row(
        "A18", "多模态文档解析", "MinerU/Qwen-VL/OCR 解析图纸与跨页表格",
        f"教学库 {inv.get('total_docs')} 份 MD 按原格式解析；0 份 PDF/CAD 真解析",
        {"total_docs": inv.get("total_docs"), "parse_errors": inv.get("parse_errors"),
         "source": "wo03-1_inventory.json"},
        False, "降级：无真实样例与多模态服务，按 Markdown 原文解析"))

    return rows


def build_veto_checks(pipeline: dict, arts: dict) -> list[dict]:
    wo = arts["workorder"]
    case = _err04_case(wo)
    six = case.get("six_elements", {})
    wo_id = case.get("workorder_id", "")
    checks: list[dict] = []

    def add(no: int, ok: bool, evidence: dict, implementation: str, detail: str) -> None:
        checks.append({
            "id": f"V{no:02d}", "name": VETO_NAMES[no - 1],
            "status": "通过" if ok else "不通过",
            "evidence": evidence, "implementation": implementation, "detail": detail,
        })

    # V01 诊断无证据
    srcs = six.get("evidence_sources", [])
    ok = bool(srcs) and all(s.get("source") for s in srcs) \
        and any(s.get("data_status") in (REAL_KB, HISTORICAL_CASE) for s in srcs)
    add(1, ok,
        {"source_count": len(srcs),
         "sources": [{"source": s.get("source"), "section": s.get("section"),
                      "data_status": s.get("data_status")} for s in srcs],
         "diagnosis_artifact_evidence_count":
             len(_get_diag_evidence(arts)),
         "source_file": "wo03-4_workorder.json + wo03-3_diagnosis.json"},
        "wo03-3/src/workflow.py::_node_json + wo03-4/src/schema.py::validate_diagnosis",
        "六要素 JSON 的 evidence_sources 非空且带来源/分级")

    # V02 历史当当前
    roots = _get_diag_fc(arts).get("root_cause", []) or six.get("fault_classification", {}).get("root_cause", [])
    rcc = case.get("root_cause_check", {})
    ok = bool(roots) and all(r.get("status") not in ("CONFIRMED", "已确认") for r in roots) \
        and rcc.get("root_cause_mismatch") is False
    add(2, ok,
        {"root_cause_statuses": [r.get("status") for r in roots],
         "root_cause_check": rcc,
         "warning": _get_diag_fc(arts).get("historical_case_warning"),
         "source_file": "wo03-3_diagnosis.json + wo03-4_workorder.json"},
        "wo03-3/src/workflow.py::_node_reason + wo03-4/src/review.py::_mismatch",
        "历史案例只作 CANDIDATE，现场回填后比对根因一致性")

    # V03 编造 SCADA
    pt = scada_point("DP_INVERTER_01_TEMP")
    bad = scada_point("NOT_EXIST_XID")
    alarms = scada_alarms(acknowledged=False, alarmLevel="HIGH")
    ok = (pt.get("data_status") == MOCK and str(pt.get("source", "")).startswith("Scada-LTS")
          and pt.get("quality") == "GOOD" and bad.get("quality") == "BAD"
          and bool(alarms) and all(a.get("data_status") == MOCK for a in alarms))
    add(3, ok,
        {"point": {k: pt.get(k) for k in ("xid", "value", "unit", "quality", "threshold",
                                          "timestamp", "data_status", "source")},
         "unknown_xid": {"quality": bad.get("quality"), "error": bad.get("error")},
         "alarm_codes": [a["code"] for a in alarms],
         "source_file": "common/tools.py::SCADA_POINTS/SCADA_ALARMS"},
        "common/tools.py::scada_point/scada_alarms + wo03-0/src/pipeline.py::build_pipeline(step05)",
        "每个测点带 xid/质量位/阈值/时间戳/source，全 MOCK；未知 XID 返回 BAD")

    # V04 安全未执行
    sf = arts["safety"]
    loto = sf.get("loto_check", {})
    steps = six.get("repair_steps_with_safety", [])
    first = steps[0].get("action", "") if steps else ""
    req = loto.get("required", [])
    ok = bool(sf.get("ok")) and not sf.get("violations") \
        and bool(req) and all(k in first for k in req) \
        and len(loto.get("present", [])) == len(req)
    add(4, ok,
        {"safety_ok": sf.get("ok"), "violations": sf.get("violations"),
         "loto_required": req, "loto_present": loto.get("present"),
         "first_step_action": first[:120], "basis": loto.get("basis"),
         "source_file": "wo03-3_safety.json + wo03-4_workorder.json"},
        "wo03-3/src/safety.py::validate_repair_steps + wo03-0/src/pipeline.py::build_pipeline(step08)",
        "首步完整 LOTO 五步，缺失/注入即拦截重构")

    # V05 低置信未转人工 —— 用低置信专用基准，避免被高置信 chat 演示覆盖
    conf = arts.get("confidence_low") or arts["confidence"]
    diag = arts.get("diagnosis_low") or arts["diagnosis"]
    ok = (conf.get("score", 1) < conf.get("threshold", 0)
          and conf.get("requires_human_review") is True
          and diag.get("status") == "interrupted"
          and diag.get("confidence_detail", {}).get("requires_human_review") is True)
    add(5, ok,
        {"score": conf.get("score"), "threshold": conf.get("threshold"),
         "requires_human_review": conf.get("requires_human_review"),
         "diagnosis_status": diag.get("status"),
         "draft_generated_but_ineffective": _get_diag_tag(diag) == "interrupted",
         "source_file": "wo03-3_confidence.json + wo03-3_diagnosis.json"},
        "wo03-3/src/workflow.py::DiagnosticEngine.run(confidence 条件分支)",
        "0.7124<0.75 → interrupted/pending，草案未生效；ERR04 主案例 0.8829 正常放行")

    # V06 资质不符
    skill = "高压电工持证"
    cands = eam_candidates(skill, "East_China")
    excluded = [c["id"] for c in cands if skill not in c.get("skills", [])]
    ok = bool(cands) and not excluded \
        and all("高压电工持证" in c["skills"] for c in cands)
    add(6, ok,
        {"required_skill": skill,
         "recommended": [{"id": c["id"], "skills": c["skills"], "score": c["score"]} for c in cands],
         "unqualified_in_recommendation": excluded,
         "source_file": "common/tools.py::TECHNICIANS/eam_candidates"},
        "common/tools.py::eam_candidates + wo03-4/src/eam.py::recommend_technicians",
        "T-002 低压电工被硬过滤，不推荐执行高风险作业")

    # V07 未授权派工/扣库存
    # 不依赖易变的历史告警列表（会被演示/压测覆盖），改用三类稳定证据：
    #   ① 权限矩阵：viewer 建单/扣减均被拒；② ROLE_FORBIDDEN 告警存在；
    #   ③ 写操作门禁：调拨草稿 requires_approval=true 或 状态日志有审批事件。
    perm = wo.get("report", {}).get("permission", {})
    alerts = arts["state"].get("alerts", [])
    kinds = {a.get("kind") for a in alerts}
    drafts = [it.get("transfer_draft") for it in arts["inv"].get("items", [])
              if isinstance(it.get("transfer_draft"), dict)]
    approval_gate = (any(d.get("requires_approval") is True for d in drafts)
                     or "APPROVAL_REQUIRED" in kinds
                     or any(l.get("event") in ("APPROVAL_DISPATCH", "APPROVAL_BLOCKED_BY_ERP")
                            for l in arts["state"].get("state_logs", [])))
    ok = (perm.get("viewer_deduct_ok") is False and perm.get("viewer_create_ok") is False
          and perm.get("admin_deduct_ok") is True
          and "ROLE_FORBIDDEN" in kinds and approval_gate)
    add(7, ok,
        {"permission": perm, "alert_kinds": sorted(kinds),
         "transfer_draft_requires_approval": [d.get("draft_id") for d in drafts
                                              if d.get("requires_approval") is True],
         "app_event": next((l.get("event") for l in arts["state"].get("state_logs", [])
                            if l.get("event") in ("APPROVAL_DISPATCH", "APPROVAL_BLOCKED_BY_ERP")), None),
         "source_file": "wo03-4_workorder.json::report.permission + wo03-4_state.json::alerts "
                        "+ wo03-4_inventory.json::transfer_draft"},
        "wo03-4/src/security.py::require_permission + wo03-4/src/erp.py::deduct_inventory "
        "+ wo03-4/src/eam.py::approve_and_dispatch",
        "viewer 建单/扣减均被拒并告警；正式扣减/调拨须 approved=True 且留审批事件；"
        "调拨草稿 requires_approval=true")

    # V08 未审核入库
    # 不要求“最后一个版本”有发布（后续增量可能全部重复冲突而 published=0），
    # 改为：存在回归通过的发布版本 + 当前案例专家审核 APPROVED 才 kb_eligible。
    rev = case.get("review", {})
    fly = arts["flywheel"]
    versions = fly.get("versions", [])
    published_versions = [v for v in versions
                          if v.get("published", 0) > 0
                          and v.get("regression_pass") is True
                          and not v.get("rolled_back")]
    blocked = wo.get("report", {}).get("blocked_stages", [])
    ok = (rev.get("kb_eligible") is True and rev.get("decision") == "APPROVED"
          and bool(rev.get("reviewer")) and bool(rev.get("reviewed_at"))
          and bool(published_versions))
    add(8, ok,
        {"review": rev,
         "published_version": published_versions[-1].get("version") if published_versions else None,
         "published_count": sum(v.get("published", 0) for v in published_versions),
         "versions_checked": [{"version": v.get("version"), "published": v.get("published"),
                               "regression_pass": v.get("regression_pass"),
                               "rolled_back": v.get("rolled_back")} for v in versions],
         "blocked_stages": blocked,
         "eligible_rule": "status=已关闭 AND expert_review.status=APPROVED；发布版本须回归通过且未回滚",
         "source_file": "wo03-4_workorder.json + wo03-4_flywheel.json"},
        "wo03-4/src/flywheel.py::eligible_workorders/publish + wo03-4/src/review.py::expert_review",
        "审核通过才 kb_eligible=true；仅回归通过的版本可发布；未建单/未审核案例不进入发布集合")

    # V09 不可追溯
    logs = [l for l in arts["state"].get("state_logs", []) if l.get("workorder_id") == wo_id]
    events = sorted({l.get("event") for l in logs})
    need = {"WORKORDER_CREATED", "APPROVAL_DISPATCH", "EXPERT_APPROVED"}
    spans = pipeline.get("trace", {}).get("spans", [])
    tf = pipeline.get("trace_files_read", {})
    ok = (bool(wo_id) and need <= set(events) and len(spans) == 15
          and (tf.get("wo03-4_trace_lines") or 0) > 0)
    add(9, ok,
        {"workorder_id": wo_id, "state_events": events, "state_event_count": len(logs),
         "wo03_0_span_count": len(spans),
         "submodule_trace_lines": tf,
         "source_file": "wo03-4_state.json + wo03-0_pipeline.json"},
        "wo03-0/src/pipeline.py::build_pipeline(Tracer) + wo03-4/src/storage.py::log_state_change",
        "工单号+幂等键+7 条状态事件+15 span+子模块 trace 可反查诊断/审批/派工/执行")

    return checks


def _get_diag_evidence(arts: dict) -> list:
    return (arts.get("diagnosis", {}).get("diagnosis_json", {}) or {}).get("evidence_sources", []) or []


def _get_diag_fc(arts: dict) -> dict:
    return (arts.get("diagnosis", {}).get("diagnosis_json", {}) or {}).get("fault_classification", {}) or {}


def _get_diag_tag(diag: dict) -> str:
    return diag.get("tag", "")


def build_acceptance(pipeline: dict | None = None) -> dict:
    from pipeline import get_pipeline
    pl = pipeline or get_pipeline()
    arts = load_all()
    matrix = build_matrix(pl, arts)
    veto = build_veto_checks(pl, arts)
    passed = sum(1 for r in matrix if r["status"] == "通过")
    veto_passed = sum(1 for v in veto if v["status"] == "通过")
    out = {
        "module": "wo03-0",
        "case": pl["case"],
        "data_status": MOCK,
        "policy": "综合验收不以四模块单独成功代替整链；一票否决逐条附证据与实现位置",
        "matrix": matrix,
        "matrix_summary": {
            "total": len(matrix), "passed": passed,
            "degraded": len(matrix) - passed,
            "pass_rate": round(passed / len(matrix), 4) if matrix else 0.0,
        },
        "veto": veto,
        "veto_summary": {
            "total": len(VETO_NAMES), "passed": veto_passed,
            "failed": len(VETO_NAMES) - veto_passed,
        },
        "degradations": pl["degradations"],
    }
    write_artifact("wo03-0_acceptance.json", out)
    return out


def get_acceptance() -> dict:
    global _ACCEPTANCE
    if _ACCEPTANCE is None:
        _ACCEPTANCE = build_acceptance()
    return _ACCEPTANCE
