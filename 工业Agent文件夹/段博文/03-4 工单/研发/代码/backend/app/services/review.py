"""
工单03-4 维修结果反馈与专家审核。

规则：
- 维修人员提交实际根因、步骤、备件、工时、试运行结果、照片/报告；
- 必须先提交反馈（状态 → 待审核）才能进入专家审核；
- 专家可通过 / 退回 / 补充 / 驳回；实际根因与 Agent 诊断不一致时打标；
- 未经专家审核通过的数据不得进入正式知识库。
"""
from datetime import datetime

from app.models import ExpertReviewRequest, FeedbackRequest, WorkOrderStatus
from app.services.knowledge import get_knowledge
from app.services.permission import get_permission
from app.services.workorder import get_workorder_service
from app.storage import get_stores


class ReviewService:
    def __init__(self):
        self.orders = get_workorder_service()
        self.stores = get_stores()

    def submit_feedback(self, workorder_id: str, request: FeedbackRequest, role: str = "technician") -> dict:
        order = self.orders.get(workorder_id)
        if not order:
            raise ValueError("工单不存在")
        get_permission().check(role, "feedback:submit", site=order["site"], target_site=order["site"])
        if order["status"] not in (WorkOrderStatus.DISPATCHED.value, WorkOrderStatus.IN_PROGRESS.value):
            raise ValueError(f"状态 {order['status']} 不允许提交维修反馈")
        if order["status"] == WorkOrderStatus.DISPATCHED.value:
            order = self.orders.transition(workorder_id, WorkOrderStatus.IN_PROGRESS.value,
                                           order["dispatch"].get("assignee", "维修人员"), "到场开始维修")
        order["feedback"] = {
            "actual_fault": {"fault_type": order["fault_type"], "confirmed_root_cause": request.actual_root_cause},
            "repair_record": {"actual_steps": request.actual_steps, "actual_spares": request.actual_spares,
                              "actual_hours": request.actual_hours},
            "trial_run_result": request.trial_run_result,
            "photos": request.photos, "reports": request.reports,
            "technician_feedback": request.technician_feedback,
            "submitted_at": datetime.now().isoformat(),
        }
        self.stores.db.save(order)
        self.stores.docs.save(order)
        order = self.orders.transition(workorder_id, WorkOrderStatus.PENDING_REVIEW.value,
                                       order["dispatch"].get("assignee", "维修人员"), "维修完成提交审核")
        order["expert_review"] = {"status": "PENDING", "reviewer": None}
        self.stores.db.save(order)
        self.stores.docs.save(order)
        self.stores.events.publish("workorder.feedback_submitted", workorder_id,
                                   {"hours": request.actual_hours, "root_cause": request.actual_root_cause})
        return order

    def expert_review(self, workorder_id: str, request: ExpertReviewRequest, role: str = "expert") -> dict:
        order = self.orders.get(workorder_id)
        if not order:
            raise ValueError("工单不存在")
        get_permission().check(role, "review:approve", site=order["site"], target_site=order["site"])
        if order["status"] != WorkOrderStatus.PENDING_REVIEW.value:
            raise ValueError(f"状态 {order['status']} 不允许专家审核")
        if request.decision not in ("approve", "return", "supplement", "reject"):
            raise ValueError("decision 仅支持 approve/return/supplement/reject")

        actual = order.get("feedback", {}).get("actual_fault", {}).get("confirmed_root_cause", "")
        candidates = [cause.get("candidate", "") for cause in order.get("root_causes", [])]
        mismatch = bool(actual) and not any(actual in candidate or candidate in actual for candidate in candidates)

        review = {"status": {"approve": "APPROVED", "return": "RETURNED", "supplement": "NEED_SUPPLEMENT",
                             "reject": "REJECTED"}[request.decision],
                  "decision": request.decision, "reviewer": request.reviewer,
                  "comment": request.comment, "timestamp": datetime.now().isoformat(),
                  "mismatch_with_agent": mismatch,
                  "agent_candidates": candidates}
        order["expert_review"] = review
        self.stores.db.save(order)
        self.stores.docs.save(order)
        self.stores.events.publish("workorder.expert_reviewed", workorder_id,
                                   {"decision": request.decision, "mismatch": mismatch})

        if request.decision == "approve":
            order = self.orders.transition(workorder_id, WorkOrderStatus.CLOSED.value,
                                           request.reviewer, "专家审核通过，工单关闭")
            publish = get_knowledge().publish(order)  # 只有审核通过才沉淀知识
            order["knowledge_version"] = publish.get("version")
            self.stores.db.save(order)
            self.stores.docs.save(order)
            self.stores.events.publish("knowledge.published", workorder_id, publish)
            return {"order": order, "knowledge": publish}
        if request.decision == "return":
            self.orders.transition(workorder_id, WorkOrderStatus.IN_PROGRESS.value,
                                   request.reviewer, "专家退回，重新维修")
        return {"order": order, "knowledge": {"status": "NOT_PUBLISHED"}}


_service = None


def get_review_service() -> ReviewService:
    global _service
    if _service is None:
        _service = ReviewService()
    return _service
