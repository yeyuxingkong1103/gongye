"""工单03-0 端到端综合流水线：港口门机 ERR04 案例 15 动作编排。

编排策略（诚实降级）：
- 优先只读消费四个子工单已落盘的 JSON 产物（03-1 知识工程 / 03-2 混合检索 /
  03-3 诊断 Agent / 03-4 工单闭环），避免回写其他工单目录；
- 现场数据侧用 common.tools 的 SCADA/ERP/EAM Mock 函数补齐，全部标 MOCK；
- 每一步用 common.trace.Tracer 记 span，并显式标注 data_status(REAL_KB/MOCK)。
"""
from __future__ import annotations

from common.config import HISTORICAL_CASE, MOCK, REAL_KB, SLANG_MAP
from common.tools import TECHNICIANS, eam_candidates, erp_inventory, scada_alarms, scada_point
from common.trace import Tracer

from paths import load_all, read_lines, write_artifact

CASE_QUERY = (
    "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，"
    "需要换什么备件，并安排维修人员。"
)
CASE_NAME = "港口门机主起升变频器 ERR04 综合实战案例"
SITE_ID = "East_China"

# 15 个动作：顺序与工单03-0原文 §5.1 完全一致
ACTION_SPECS = [
    (1, "fault_report", "故障提报", "wo03-0(案例设定)"),
    (2, "slang_rewrite", "黑话转写", "wo03-2/slang + common.config"),
    (3, "knowledge_retrieve", "知识检索", "wo03-2/hybrid"),
    (4, "graph_expand", "图谱增强", "wo03-1/graph"),
    (5, "scada_verify", "SCADA校验", "common.tools"),
    (6, "evidence_fusion", "证据融合", "wo03-3/confidence"),
    (7, "diagnosis", "诊断", "wo03-3→wo03-4 诊断JSON"),
    (8, "safety_gate", "安全校验", "wo03-3/safety"),
    (9, "json_output", "JSON输出", "wo03-3/schema + wo03-4/schema"),
    (10, "erp_spares", "ERP备件", "common.tools + wo03-4/erp"),
    (11, "shortage_check", "缺件判断", "wo03-4/erp"),
    (12, "dispatch", "派工", "common.tools + wo03-4/eam"),
    (13, "approval", "审批", "wo03-4/review + state_logs"),
    (14, "workorder_create", "工单创建", "wo03-4/workflow"),
    (15, "knowledge_deposit", "数据沉淀", "wo03-4/flywheel"),
]

DEGRADATIONS = [
    "ERR04/IGBT/汇川/88℃ 等均为母胎 MOCK 设定，教学知识库对应词计数为 0（_CONVENTIONS §4.1）",
    "本机无真实 SCADA/ERP/EAM 服务：现场数据用 common.tools Mock 仿真，接口成功率口径=MOCK 契约",
    "Neo4j/Milvus/Qdrant 未连接：图谱仅 MERGE Cypher/JSON 快照，向量为 hash 降级",
    "MinerU/Qwen-VL/OCR 未真跑：教学库均为 Markdown，多模态解析按原格式降级",
    "LLM 未调用：诊断走确定性规则加权，置信度非模型自报概率",
    "本工单只读消费子工单产物，不调用会回写其他工单目录的函数",
]

_PIPELINE: dict | None = None


def _get(d, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and k in d:
            d = d[k]
        elif isinstance(d, (list, tuple)) and isinstance(k, int) and -len(d) <= k < len(d):
            d = d[k]
        else:
            return default
    return d


def _err04_case(wo_art: dict) -> dict:
    """从 03-4 产物中挑 ERR04 成功案例；不新建、不写库。"""
    for c in _get(wo_art, "cases", default=[]):
        if c.get("ok") and _get(c, "six_elements", "fault_classification", "fault_code") == "ERR04":
            return c
    return {}


def build_pipeline() -> dict:
    arts = load_all()
    tracer = Tracer()
    actions: list[dict] = []
    degradations = list(DEGRADATIONS)

    def push(seq: int, key: str, summary: str, evidence: dict,
             data_status: str, status: str = "completed") -> None:
        spec = ACTION_SPECS[seq - 1]
        assert spec[0] == seq and spec[1] == key
        actions.append({
            "seq": seq, "key": key, "name": spec[2], "owner": spec[3],
            "status": status, "data_status": data_status,
            "summary": summary, "evidence": evidence,
        })

    wo_art = arts["workorder"]
    case = _err04_case(wo_art)
    six = case.get("six_elements", {})
    wo_id = case.get("workorder_id", "")

    # 01 故障提报（母胎设定，MOCK）
    with tracer.span("01_fault_report", module="wo03-0", data_status=MOCK):
        push(1, "fault_report",
             "接收港口门机主起升变频器 ERR04 一线报修原话",
             {"query": CASE_QUERY, "case": CASE_NAME, "source": "工单03-0原文§5.1(母胎设定)"},
             MOCK)

    # 02 黑话转写（映射来自 SLANG_MAP；母胎短码为 MOCK）
    with tracer.span("02_slang_rewrite", module="wo03-2/slang", data_status=MOCK):
        hits = [(s, std, code) for s, (std, code) in SLANG_MAP.items() if s in CASE_QUERY]
        slang, canonical, code_hint = hits[0] if hits else ("", "", "")
        push(2, "slang_rewrite",
             f"黑话“{slang}”转写为标准术语“{canonical}”，保留故障码",
             {"slang": slang, "canonical": canonical, "code_hint": code_hint,
              "fault_code_retained": "ERR04", "slang_map_size": len(SLANG_MAP),
              "source": "common/config.py::SLANG_MAP"},
             MOCK, "completed" if bool(hits) else "degraded")

    # 03 知识检索（检索引擎 REAL_KB，ERR04 命中内容 MOCK/历史）
    with tracer.span("03_knowledge_retrieve", module="wo03-2/hybrid", data_status=MOCK):
        ret = arts["retrieval"]
        cmp_art = arts["retrieval_compare"]
        srcs = _get(arts, "diagnosis", "diagnosis_json", "evidence_sources", default=[])
        push(3, "knowledge_retrieve",
             "双路召回+RRF+Rerank+图谱增强，Top-3 带来源标注",
             {"hit3_baseline": _get(ret, "hit3", "baseline"),
              "hit3_enhanced": _get(ret, "hit3", "enhanced"),
              "hit3_target": _get(ret, "hit3", "target"),
              "dataset_size": cmp_art.get("dataset_size"),
              "mock_count": cmp_art.get("mock_count"),
              "top_evidence": [{"source": s.get("source"), "data_status": s.get("data_status")}
                               for s in srcs[:2]],
              "source": "wo03-2/data/artifacts/wo03-2_analysis.json"},
             MOCK, "completed" if ret.get("hit3", {}).get("enhanced") is not None else "degraded")

    # 04 图谱增强（图谱本身 REAL_KB，ERR04 无对应节点，显式标注）
    with tracer.span("04_graph_expand", module="wo03-1/graph", data_status=REAL_KB):
        g = arts["graph"]
        push(4, "graph_expand",
             "设备-故障-根因-措施-备件 五元组图谱关联查询",
             {"nodes": g.get("nodes"), "edges": g.get("edges"),
              "five_tuple": g.get("five_tuple"),
              "entities": _get(arts, "entities", "stats", "entity_total"),
              "err04_node_present": False,
              "source": "wo03-1/data/artifacts/wo03-1_graph_stats.json"},
             REAL_KB, "completed" if g.get("nodes") else "degraded")

    # 05 SCADA 校验（全部 MOCK）
    with tracer.span("05_scada_verify", module="common.tools", data_status=MOCK):
        xids = ["DP_INVERTER_01_TEMP", "DP_INVERTER_01_DC_VOLT",
                "DP_MAIN_CURRENT_A", "DP_INVERTER_01_FREQ"]
        points = [scada_point(x) for x in xids]
        alarms = scada_alarms(acknowledged=False, alarmLevel="HIGH")
        push(5, "scada_verify",
             "读取 4 个测点+1 条活跃告警，-cross 阈值校验（仿真）",
             {"points": [{"xid": p["xid"], "value": p.get("value"), "unit": p.get("unit"),
                          "quality": p.get("quality"), "threshold": p.get("threshold"),
                          "data_status": p.get("data_status")} for p in points],
              "alarms": [{"code": a["code"], "desc": a["desc"], "data_status": a.get("data_status")}
                         for a in alarms],
              "source": "common/tools.py::scada_point/scada_alarms"},
             MOCK,
             "completed" if all(p.get("quality") == "GOOD" for p in points) and alarms else "degraded")

    # 06 证据融合（多源标注，含 MOCK 测点 → 整体 MOCK）
    with tracer.span("06_evidence_fusion", module="wo03-3/confidence", data_status=MOCK):
        evs = _get(arts, "diagnosis", "diagnosis_json", "evidence_sources", default=[])
        by_status: dict[str, int] = {}
        for e in evs:
            by_status[e.get("data_status", "UNKNOWN")] = by_status.get(e.get("data_status", "UNKNOWN"), 0) + 1
        push(6, "evidence_fusion",
             f"融合 {len(evs)} 条证据，按 REAL_KB/HISTORICAL_CASE/MOCK 分级",
             {"evidence_count": len(evs), "by_status": by_status,
              "formula": _get(arts, "confidence", "formula"),
              "source": "wo03-3/data/artifacts/wo03-3_diagnosis.json"},
             MOCK, "completed" if evs else "degraded")

    # 07 诊断（03-4 产物中的 03-3 六要素 JSON，MOCK 场景）
    with tracer.span("07_diagnosis", module="wo03-3→wo03-4", data_status=MOCK):
        fc = six.get("fault_classification", {})
        push(7, "diagnosis",
             f"输出诊断：{fc.get('fault_type')}（{fc.get('fault_code')}）",
             {"fault_type": fc.get("fault_type"), "fault_code": fc.get("fault_code"),
              "device_id": fc.get("device_id"),
              "root_cause": _get(fc, "root_cause", 0, "candidate"),
              "confidence_score": six.get("confidence_score"),
              "source": "wo03-4/data/artifacts/wo03-4_workorder.json::cases[ERR04]"},
             MOCK, "completed" if fc.get("fault_code") == "ERR04" else "degraded")

    # 08 安全校验（LOTO 来自教学红线原文 → REAL_KB）
    with tracer.span("08_safety_gate", module="wo03-3/safety", data_status=REAL_KB):
        sf = arts["safety"]
        loto = sf.get("loto_check", {})
        steps = six.get("repair_steps_with_safety", [])
        first = steps[0].get("action", "") if steps else ""
        required = loto.get("required", [])
        push(8, "safety_gate",
             "维修步骤首步强制 LOTO 五步，缺失即拦截重构",
             {"safety_ok": sf.get("ok"), "violations": sf.get("violations"),
              "loto_required": required, "loto_present": loto.get("present"),
              "first_step": first[:90],
              "first_step_is_loto": all(k in first for k in required) if required else False,
              "basis": loto.get("basis"),
              "source": "wo03-3/data/artifacts/wo03-3_safety.json"},
             REAL_KB,
             "completed" if sf.get("ok") and required and all(k in first for k in required)
             else "degraded")

    # 09 结构化 JSON（六字段合规，内容 MOCK）
    with tracer.span("09_json_output", module="wo03-3/schema", data_status=MOCK):
        val = _get(wo_art, "validation", 0, default={})
        push(9, "json_output", "强制六字段诊断 JSON 输出并校验",
             {"fields": list(six.keys()), "compliance_rate": val.get("compliance_rate"),
              "field_count": val.get("field_count"), "schema": val.get("schema"),
              "source": "wo03-4/data/artifacts/wo03-4_workorder.json::validation[0]"},
             MOCK, "completed" if val.get("compliance_rate") == 1.0 else "degraded")

    # 10 ERP 备件（MOCK）
    with tracer.span("10_erp_spares", module="common.tools/erp", data_status=MOCK):
        part = _get(six, "required_spares", 0, "part_no") or "SP-INV-IGBT-03"
        inv = erp_inventory(part)
        push(10, "erp_spares", f"查 ERP（MOCK）备件 {part} 库存与安全线",
             {"part_no": part, "local_stock": inv.get("local_stock"),
              "safety_stock": inv.get("safety_stock"), "bin_location": inv.get("bin_location"),
              "data_status": inv.get("data_status"), "source": "common/tools.py::erp_inventory"},
             MOCK, "completed" if inv.get("local_stock") is not None else "degraded")

    # 11 缺件判断（MOCK）
    with tracer.span("11_shortage_check", module="wo03-4/erp", data_status=MOCK):
        fuse = erp_inventory("SP-INV-FUSE-01")
        inv_art = arts["inventory"]
        item = next((i for i in inv_art.get("items", []) if i.get("part_no") == "SP-INV-FUSE-01"), {})
        push(11, "shortage_check",
             "熔断器本地库存为 0，触发缺件预警与跨仓调拨草稿（需审批）",
             {"part_no": "SP-INV-FUSE-01", "local_stock": fuse.get("local_stock"),
              "is_shortage": fuse.get("is_shortage"),
              "shortage_count": inv_art.get("shortage_count"),
              "blocked": inv_art.get("blocked"),
              "transfer_draft": item.get("transfer_draft"),
              "source": "wo03-4/data/artifacts/wo03-4_inventory.json"},
             MOCK, "completed" if fuse.get("is_shortage") else "degraded")

    # 12 派工（资质硬过滤，MOCK）
    with tracer.span("12_dispatch", module="wo03-4/eam", data_status=MOCK):
        skill = "高压电工持证"
        cands = eam_candidates(skill, SITE_ID)
        excluded = [t["id"] for t in TECHNICIANS
                    if t["site"] != SITE_ID or skill not in t["skills"]]
        push(12, "dispatch", "按资质硬过滤推荐高压作业技师（须主管确认）",
             {"required_skill": skill,
              "recommended": [{"id": c["id"], "name": c["name"], "score": c["score"]} for c in cands],
              "hard_filter_excluded": excluded, "supervisor": "supervisor",
              "source": "common/tools.py::eam_candidates"},
             MOCK, "completed" if cands and excluded else "degraded")

    # 13 审批（主管+专家审核留痕，MOCK）
    with tracer.span("13_approval", module="wo03-4/review", data_status=MOCK):
        logs = _get(arts, "state", "state_logs", default=[])
        approvals = [{"event": l.get("event"), "operator": l.get("operator"),
                      "changed_at": l.get("changed_at")}
                     for l in logs if wo_id and l.get("workorder_id") == wo_id
                     and "APPROV" in str(l.get("event", ""))]
        rev = case.get("review", {})
        push(13, "approval", "主管审批派工 + 专家审核完工结果（全程留痕）",
             {"workorder_id": wo_id, "approval_events": approvals[:4],
              "reviewer": rev.get("reviewer"), "decision": rev.get("decision"),
              "reviewed_at": rev.get("reviewed_at"), "kb_eligible": rev.get("kb_eligible"),
              "source": "wo03-4/data/artifacts/wo03-4_state.json::state_logs"},
             MOCK,
             "completed" if approvals and rev.get("kb_eligible") else "degraded")

    # 14 工单创建（幂等 + 六态，MOCK）
    with tracer.span("14_workorder_create", module="wo03-4/workflow", data_status=MOCK):
        idem = _get(wo_art, "report", "idempotency", default={})
        push(14, "workorder_create", f"生成唯一工单 {wo_id}（幂等键+状态机）",
             {"workorder_id": wo_id, "id_format": _get(wo_art, "report", "workorder_id_format", default=[])[:2],
              "retry_created": idem.get("retry_created"), "retry_reason": idem.get("retry_reason"),
              "states": _get(arts, "state", "states", default=[]),
              "source": "wo03-4/data/artifacts/wo03-4_workorder.json::report.idempotency"},
             MOCK, "completed" if wo_id and idem.get("retry_created") is False else "degraded")

    # 15 数据沉淀（仅审核通过工单入库，MOCK）
    with tracer.span("15_knowledge_deposit", module="wo03-4/flywheel", data_status=MOCK):
        fly = arts["flywheel"]
        versions = fly.get("versions", [])
        push(15, "knowledge_deposit", "审核通过维修记录沉淀为知识案例（快照+版本+Commit）",
             {"eligible_rule": "status=已关闭 AND expert_review.status=APPROVED",
              "kb_eligible": _get(case, "review", "kb_eligible"),
              "version_count": len(versions),
              "current_version": versions[-1].get("version") if versions else None,
              "case_count": len(fly.get("cases", [])),
              "exception_queue_size": len(fly.get("exception_queue", [])),
              "source": "wo03-4/data/artifacts/wo03-4_flywheel.json"},
             MOCK, "completed" if versions and _get(case, "review", "kb_eligible") else "degraded")

    if any(a["status"] == "degraded" for a in actions):
        degradations.append("部分步骤产物缺失/证据不足，已标 degraded，未以单模块成功代替整链通过")

    completed = sum(1 for a in actions if a["status"] == "completed")
    out = {
        "module": "wo03-0",
        "case": CASE_NAME,
        "query": CASE_QUERY,
        "site_id": SITE_ID,
        "data_status": MOCK,
        "actions": actions,
        "summary": {
            "total_actions": len(ACTION_SPECS),
            "completed_actions": completed,
            "chain_complete": completed == len(ACTION_SPECS),
            "by_data_status": {
                REAL_KB: sum(1 for a in actions if a["data_status"] == REAL_KB),
                MOCK: sum(1 for a in actions if a["data_status"] == MOCK),
                HISTORICAL_CASE: 0,
            },
        },
        "trace": tracer.result(module="wo03-0", case=CASE_NAME,
                               session_id="wo03-0-err04-e2e"),
        "trace_files_read": {
            "wo03-3_trace_lines": len(read_lines("trace_wo03-3")),
            "wo03-4_trace_lines": len(read_lines("trace_wo03-4")),
        },
        "degradations": degradations,
    }
    write_artifact("wo03-0_pipeline.json", out)
    return out


def get_pipeline() -> dict:
    global _PIPELINE
    if _PIPELINE is None:
        _PIPELINE = build_pipeline()
    return _PIPELINE
