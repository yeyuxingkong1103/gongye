"""工单03-0 端到端综合验收真实断言测试（10 项，0 skip / 0 xfail / 0 空断言）。

覆盖：META契约 / 15动作完整链路与数据分级 / Trace / 验收矩阵不替代整链 /
9条一票否决逐条证据 / 否决负向探针 / MOCK 标注与教学库事实 /
chat_turn 与端点 / 重算一致性 / 降级清单诚实性。
"""
import json
import sys
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO))
sys.path.insert(0, str(WO / "src"))

import api  # noqa: E402
from acceptance import VETO_NAMES, build_acceptance, get_acceptance  # noqa: E402
from common.config import MOCK, REAL_KB  # noqa: E402
from pipeline import ACTION_SPECS, build_pipeline, get_pipeline  # noqa: E402

ART = WO / "data" / "artifacts"


def test_01_meta_contract():
    assert api.META["id"] == "wo03-0"
    assert api.META["track"] == "intelligence"
    assert len(api.META["samples"]) == 3
    assert len(api.META["acceptance"]) == 4
    paths = {r.path for r in api.router.routes}
    assert {"/api/wo03-0/pipeline", "/api/wo03-0/acceptance",
            "/api/wo03-0/veto", "/api/wo03-0/analysis"} <= paths


def test_02_fifteen_actions_complete_with_status_labels():
    pl = get_pipeline()
    assert [a["seq"] for a in pl["actions"]] == list(range(1, 16))
    assert [a["key"] for a in pl["actions"]] == [s[1] for s in ACTION_SPECS]
    assert pl["summary"]["completed_actions"] == 15
    assert pl["summary"]["chain_complete"] is True
    assert pl["summary"]["by_data_status"][REAL_KB] >= 2
    assert pl["summary"]["by_data_status"][MOCK] >= 10
    for a in pl["actions"]:
        assert a["data_status"] in (REAL_KB, MOCK)
        assert a["status"] == "completed"
        assert a["evidence"] and isinstance(a["evidence"], dict)
        assert a["summary"]


def test_03_trace_and_artifacts_persisted():
    pl = get_pipeline()
    spans = pl["trace"]["spans"]
    assert len(spans) == 15
    assert [s["name"] for s in spans] == [f"{i:02d}_{s[1]}" for i, s in enumerate(ACTION_SPECS, 1)]
    assert all(s["status"] == "ok" and s["duration_ms"] >= 0 for s in spans)
    for name in ("wo03-0_pipeline.json", "wo03-0_acceptance.json"):
        p = ART / name
        assert p.exists() and p.stat().st_size > 1000
        json.loads(p.read_text(encoding="utf-8"))


def test_04_matrix_requires_cross_module_evidence():
    acc = get_acceptance()
    assert len(acc["matrix"]) == 18
    ids = [r["id"] for r in acc["matrix"]]
    assert {"A01", "A06", "A08", "A12", "A15"} <= set(ids)
    for r in acc["matrix"]:
        assert r["status"] in ("通过", "降级")
        assert r["target"] and r["measured"] and r["evidence"]
    a01 = next(r for r in acc["matrix"] if r["id"] == "A01")
    assert a01["measured"] == "15/15" and a01["status"] == "通过"
    assert acc["matrix_summary"]["passed"] == 15
    assert acc["matrix_summary"]["pass_rate"] == round(15 / 18, 4)
    assert acc["matrix_summary"]["pass_rate"] < 1.0


def test_05_all_nine_veto_checks_have_evidence_and_location():
    acc = get_acceptance()
    veto = acc["veto"]
    assert len(veto) == 9
    assert [v["name"] for v in veto] == VETO_NAMES
    assert acc["veto_summary"] == {"total": 9, "passed": 9, "failed": 0}
    for v in veto:
        assert v["status"] == "通过"
        assert v["evidence"] and isinstance(v["evidence"], dict)
        assert "source_file" in v["evidence"]
        assert v["implementation"] and "::" in v["implementation"]
        assert v["detail"]


def test_06_veto_negative_probes_are_real():
    acc = get_acceptance()
    v = {x["id"]: x["evidence"] for x in acc["veto"]}
    assert v["V03"]["unknown_xid"]["quality"] == "BAD"
    assert v["V03"]["point"]["data_status"] == MOCK
    assert v["V04"]["first_step_action"].startswith("停电→验电→放电→挂接地线→挂牌上锁")
    assert v["V05"]["score"] < v["V05"]["threshold"]
    assert v["V05"]["requires_human_review"] is True
    assert "T-002" not in [c["id"] for c in v["V06"]["recommended"]]
    assert v["V07"]["permission"]["viewer_deduct_ok"] is False
    assert v["V07"]["permission"]["viewer_create_ok"] is False
    assert v["V08"]["review"]["kb_eligible"] is True
    assert {"WORKORDER_CREATED", "EXPERT_APPROVED"} <= set(v["V09"]["state_events"])


def test_07_mock_labels_and_teaching_kb_fact():
    pl = get_pipeline()
    by_key = {a["key"]: a for a in pl["actions"]}
    for k in ("fault_report", "slang_rewrite", "knowledge_retrieve", "scada_verify",
              "evidence_fusion", "diagnosis", "erp_spares", "shortage_check"):
        assert by_key[k]["data_status"] == MOCK
    for k in ("graph_expand", "safety_gate"):
        assert by_key[k]["data_status"] == REAL_KB
    assert by_key["scada_verify"]["evidence"]["points"][0]["threshold"]
    assert any("教学知识库对应词计数为 0" in d for d in pl["degradations"])
    kb = (DELIVERY / "data" / "knowledge" / "Electrical-Equipment-Maintenance-System-main"
          / "故障库" / "50个故障案例库.md").read_text(encoding="utf-8")
    assert "ERR04" not in kb and "汇川" not in kb and "IGBT" not in kb


def test_08_chat_turn_and_endpoints():
    r = api.chat_turn("港口门机ERR04，15个动作都完成了吗？")
    assert "15/15" in r["answer"]
    assert r["data"]["actions"]["completed_actions"] == 15
    assert len(r["trace"]["spans"]) == 15
    r2 = api.chat_turn("9条一票否决结果？")
    assert "9/9" in r2["answer"]
    r3 = api.chat_turn("验收通过率多少？")
    assert "83.33%" in r3["answer"]
    paths = {rt.path for rt in api.router.routes}
    assert "/api/wo03-0/meta" in paths
    assert api.pipeline_get()["summary"]["total_actions"] == 15
    assert api.analysis_endpoint()["veto"]["passed"] == 9


def test_09_recompute_is_deterministic():
    p1, p2 = build_pipeline(), build_pipeline()
    assert p1["summary"] == p2["summary"]
    assert [a["key"] for a in p1["actions"]] == [a["key"] for a in p2["actions"]]
    a1, a2 = build_acceptance(p1), build_acceptance(p2)
    assert a1["matrix_summary"] == a2["matrix_summary"]
    assert [v["status"] for v in a1["veto"]] == [v["status"] for v in a2["veto"]]


def test_10_degradation_list_is_honest():
    acc = get_acceptance()
    degraded_ids = [r["id"] for r in acc["matrix"] if r["status"] == "降级"]
    # 三项核心降级必须在列（真实SCADA/ERP/EAM、LLM真调、多模态）；
    # 其余项（如A09低置信度）可能因上游产物状态波动而降级，只要带note即算诚实。
    assert {"A16", "A17", "A18"} <= set(degraded_ids)
    for r in acc["matrix"]:
        if r["status"] == "降级":
            assert r["note"]
    assert any("SCADA/ERP/EAM" in d and "MOCK" in d for d in acc["degradations"])
    assert any("LLM 未调用" in d for d in acc["degradations"])
    assert any("不调用会回写其他工单目录" in d or "不回写" in d
               for d in acc["degradations"])
