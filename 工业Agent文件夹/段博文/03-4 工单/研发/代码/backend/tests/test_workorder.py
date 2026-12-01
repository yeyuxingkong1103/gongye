"""03-4 单元测试：建单拦截、幂等、状态机、派工资质、权限。"""
import asyncio
import copy
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import DispatchApprovalRequest, FeedbackRequest, ExpertReviewRequest
from app.services.dispatch import get_dispatch
from app.services.review import get_review_service
from app.services.workorder import WorkOrderIntercepted, get_workorder_service

DIAG = json.loads((Path(__file__).resolve().parents[1] / "data" / "diagnosis_sample.json").read_text(encoding="utf-8"))


def make_diag():
    diag = copy.deepcopy(DIAG)
    diag["diagnosis_id"] = "DIA-TEST-" + uuid.uuid4().hex[:10]
    return diag


def create():
    return asyncio.run(get_workorder_service().create_from_diagnosis(make_diag()))


def test_create_order_with_spares_and_dispatch():
    order = create()
    assert order["status"] == "待审批"
    assert order["spares"][0]["part_no"] == "SP-INV-IGBT-03"
    assert order["spares"][0]["is_shortage"] is True
    assert order["transfer_drafts"][0]["status"] == "DRAFT"
    assert order["dispatch"]["recommended"]


def test_idempotent_create():
    diag = make_diag()
    service = get_workorder_service()
    first = asyncio.run(service.create_from_diagnosis(diag))
    second = asyncio.run(service.create_from_diagnosis(diag))
    assert second["workorder_id"] == first["workorder_id"]
    assert second["idempotent"] is True


def test_intercept_missing_evidence():
    diag = make_diag()
    diag["evidence_sources"] = []
    try:
        asyncio.run(get_workorder_service().create_from_diagnosis(diag))
        assert False, "应当拦截"
    except WorkOrderIntercepted as exc:
        assert "证据链为空" in str(exc)


def test_intercept_safety_failure():
    diag = make_diag()
    diag["safety_check"]["passed"] = False
    try:
        asyncio.run(get_workorder_service().create_from_diagnosis(diag))
        assert False, "应当拦截"
    except WorkOrderIntercepted as exc:
        assert "安全校验未通过" in str(exc)


def test_illegal_transition_rejected():
    order = create()
    try:
        get_workorder_service().transition(order["workorder_id"], "已关闭", "测试员")
        assert False, "非法流转应被拒绝"
    except ValueError as exc:
        assert "非法状态流转" in str(exc)


def test_dispatch_requires_qualification_and_permission():
    order = create()
    service = get_workorder_service()
    # 赵磊(T-1003) 无低压电工证，不在推荐名单 → 拒绝
    try:
        service.approve_dispatch(order["workorder_id"], "T-1003", "王主管")
        assert False, "无证人员不得派工"
    except ValueError as exc:
        assert "推荐名单" in str(exc)
    # 维修工角色越权审批 → 拒绝
    try:
        service.approve_dispatch(order["workorder_id"], order["dispatch"]["recommended"][0]["technician_id"],
                                 "王强", role="technician")
        assert False, "维修工不得审批派工"
    except Exception as exc:
        assert "权限" in str(exc)


def test_full_loop_and_knowledge_publish():
    order = create()
    service = get_workorder_service()
    top = order["dispatch"]["recommended"][0]["technician_id"]
    order = service.approve_dispatch(order["workorder_id"], top, "王主管")
    assert order["status"] == "已派工" and order["eam_workorder_no"]
    review = get_review_service()
    order = review.submit_feedback(order["workorder_id"], FeedbackRequest(
        actual_root_cause="IGBT 功率模块或驱动板异常",
        actual_steps=["停电验电放电挂接地线挂牌上锁", "更换模块", "空载试运行"],
        actual_hours=2.5, trial_run_result="正常",
        technician_feedback="测试工单，建议季度清灰"))
    assert order["status"] == "待审核"
    result = review.expert_review(order["workorder_id"], ExpertReviewRequest(
        decision="approve", reviewer="李专家", comment="自动化测试归档"))
    assert result["order"]["status"] == "已关闭"
    assert result["knowledge"]["status"] in ("PUBLISHED", "DUPLICATE_SKIPPED")
