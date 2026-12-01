"""工单03-3 补强：Supervisor + 3 Agent 结构化 Handoff、冲突仲裁与架构选型。"""
import json
import sys
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

import multi_agent  # noqa: E402


def test_multi_agent_err04_two_handoffs_with_complete_context():
    sup = multi_agent.Supervisor()
    r = sup.run("主起升汇川变频器跳红灯报04，设备启动不了，需要换什么备件，安排维修人员",
                "pytest-multi-err04")
    assert r["supervisor"]["handoff_count"] == 2
    assert r["supervisor"]["handoff_count"] <= r["supervisor"]["max_handoff"] == 8
    assert r["diagnosis"]["fault_code"] == "ERR04"
    assert r["diagnosis"]["requires_human_review"] is False
    for h in r["handoffs"]:
        ctx = h["context"]
        assert ctx["diagnosis_json"] and ctx["evidence_chain"]
        assert ctx["state_snapshot"] and ctx["safety_first_step"]
        assert h["context_complete"] is True
    # 备件核验真实发生（ERP Mock）
    assert r["spare_result"]["erp_checked"] is True
    part = next(p for p in r["spare_result"]["parts"] if p["part_no"] == "SP-INV-IGBT-03")
    assert part["local_stock"] == 4 and part["is_shortage"] is False
    # 派工只给推荐，不执行写操作；资质硬过滤生效
    assert r["dispatch"]["write_executed"] is False
    assert r["dispatch"]["recommended"] and r["dispatch"]["recommended"][0]["id"] == "T-001"
    assert all("高压电工持证" in c["skills"] for c in r["dispatch"]["recommended"])
    assert r["final_status"] == "READY_FOR_APPROVAL"


def test_low_confidence_never_dispatches_and_artifacts_not_polluted():
    snap = multi_agent._snapshot_artifacts()
    try:
        sup = multi_agent.Supervisor()
        r = sup.run("设备运行有点异常，帮忙诊断一下", "pytest-multi-low")
    finally:
        multi_agent._restore_artifacts(snap)
    assert r["diagnosis"]["requires_human_review"] is True
    assert r["final_status"] == "HUMAN_REVIEW_REQUIRED"
    assert r["dispatch"]["skipped"] is True
    assert r["dispatch"]["write_executed"] is False
    # 低置信仍会做备件核验（只读），但不得派工
    assert r["spare_result"]["erp_checked"] is True


def test_architecture_comparison_and_prompt_matrix():
    c = json.loads((WO / "data" / "artifacts" / "wo03-3_architecture_comparison.json")
                   .read_text(encoding="utf-8"))
    assert c["dataset_size"] == 10
    assert c["diagnosis_accuracy"]["single"] == c["diagnosis_accuracy"]["multi"] == 1.0
    assert c["task_closure_rate"]["single"] == 0.0
    assert c["task_closure_rate"]["multi"] > 0.0
    assert c["avg_handoffs"]["multi"] > 0
    assert "多 Agent" in c["selection_conclusion"]
    m = (WO / "MODEL_PROMPT_MATRIX.md").read_text(encoding="utf-8")
    for k in ["P1", "P2", "回滚", "MAX_HANDOFF", "Schema 合规", "注入"]:
        assert k in m, k
