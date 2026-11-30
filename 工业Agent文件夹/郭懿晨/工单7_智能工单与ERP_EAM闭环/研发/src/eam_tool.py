"""工单7（03-4）—— EAM 智能派工与显式状态机。

资质硬性过滤后再加权评分（S 技能 / E 经验 / W 负荷 / L 基地），无资质者
不得因其他维度高分被选中。工单状态机：待创建→待审批→已派工→维修中→
待审核→已关闭（可取消/退回）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.models import WorkOrder, WorkOrderStatus   # noqa: E402

# 技师池（含资质、经验、负荷、基地）
TECHNICIANS = [
    {"name": "张工", "skills": ["高压电工持证", "变频器"], "experience": 5, "load": 2, "site": "East_China"},
    {"name": "李工", "skills": ["高压电工持证"], "experience": 3, "load": 5, "site": "East_China"},
    {"name": "王工", "skills": ["低压电工"], "experience": 4, "load": 1, "site": "East_China"},
    {"name": "赵工", "skills": ["高压电工持证", "IGBT"], "experience": 8, "load": 1, "site": "South_China"},
]

VALID_TRANSITIONS: Dict[str, List[str]] = {
    WorkOrderStatus.PENDING_CREATE.value: [WorkOrderStatus.PENDING_APPROVAL.value, WorkOrderStatus.CANCELLED.value],
    WorkOrderStatus.PENDING_APPROVAL.value: [WorkOrderStatus.DISPATCHED.value, WorkOrderStatus.CANCELLED.value],
    WorkOrderStatus.DISPATCHED.value: [WorkOrderStatus.REPAIRING.value, WorkOrderStatus.CANCELLED.value],
    WorkOrderStatus.REPAIRING.value: [WorkOrderStatus.PENDING_REVIEW.value],
    WorkOrderStatus.PENDING_REVIEW.value: [WorkOrderStatus.CLOSED.value, WorkOrderStatus.REPAIRING.value],
    WorkOrderStatus.CLOSED.value: [],
}


class EAMTool:
    """EAM 派工与状态流转。"""

    def __init__(self, technicians: Optional[List[dict]] = None) -> None:
        self.technicians = technicians or TECHNICIANS
        self.load_delta: Dict[str, int] = {}

    def match(self, required_skill: str, site_id: str) -> List[dict]:
        """资质硬性过滤 + 加权评分，返回推荐名单及匹配原因。"""
        candidates = []
        for t in self.technicians:
            # 硬性过滤：不具备资质直接排除
            if required_skill and required_skill not in t["skills"]:
                continue
            s = 1.0 if required_skill in t["skills"] else 0.5
            e = min(1.0, t["experience"] / 10)
            load = t["load"] + self.load_delta.get(t["name"], 0)
            w = max(0.0, 1 - load / 8)
            l = 1.0 if t["site"] == site_id else 0.5
            score = round(0.4 * s + 0.25 * e + 0.2 * w + 0.15 * l, 4)
            candidates.append({
                "name": t["name"], "skill": "/".join(t["skills"]), "site": t["site"],
                "load": load, "experience": t["experience"], "match_score": score,
                "reason": f"资质匹配S={s}, 经验E={e:.2f}, 负荷W={w:.2f}, 基地L={l}",
            })
        return sorted(candidates, key=lambda x: x["match_score"], reverse=True)

    def transition(self, workorder: WorkOrder, to_status: str, operator: str, note: str = "") -> bool:
        """执行一次合法状态流转（非法则拒绝）。"""
        current = workorder.status
        if to_status not in VALID_TRANSITIONS.get(current, []):
            return False
        workorder.log_state(current, to_status, operator, note)
        workorder.status = to_status
        return True

    def create_and_dispatch(self, workorder: WorkOrder, approved: bool = False,
                            operator: str = "系统") -> dict:
        """建单：先进入待审批；审批通过后才派工（写操作需人工确认）。"""
        self.transition(workorder, WorkOrderStatus.PENDING_APPROVAL.value, "Agent", "智能建单")
        candidates = self.match(workorder.assignee_skill_required, workorder.site_id)
        if not candidates:
            return {"workorder_id": workorder.workorder_id, "status": workorder.status,
                    "candidates": [], "error": "无满足资质人员"}
        if not approved:
            return {"workorder_id": workorder.workorder_id, "status": workorder.status,
                    "candidates": candidates, "approval_required": True}
        # 审批通过：派给评分最高者
        best = candidates[0]
        self.transition(workorder, WorkOrderStatus.DISPATCHED.value, operator,
                        f"审批通过，派给 {best['name']}")
        workorder.assignee = best["name"]
        workorder.approval = {"approved": True, "by": operator, "assignee": best["name"]}
        self.load_delta[best["name"]] = self.load_delta.get(best["name"], 0) + 1
        return {"workorder_id": workorder.workorder_id, "status": workorder.status,
                "assignee": best["name"], "candidates": candidates}

    def feedback(self, workorder: WorkOrder, record: dict, operator: str = "技师") -> bool:
        """维修回填：已派工→维修中→待审核。"""
        if workorder.status == WorkOrderStatus.DISPATCHED.value:
            self.transition(workorder, WorkOrderStatus.REPAIRING.value, operator, "开始维修")
        workorder.state_log.append({"from": workorder.status, "to": workorder.status,
                                    "operator": operator, "note": {"feedback": record},
                                    "timestamp": workorder.created_at})
        return self.transition(workorder, WorkOrderStatus.PENDING_REVIEW.value, operator, "完工提交")

    def review(self, workorder: WorkOrder, decision: str, reviewer: str = "专家") -> bool:
        """专家审核：通过→关闭；退回→维修中。"""
        if decision == "pass":
            return self.transition(workorder, WorkOrderStatus.CLOSED.value, reviewer, "审核通过")
        return self.transition(workorder, WorkOrderStatus.REPAIRING.value, reviewer, "退回补充")


if __name__ == "__main__":
    eam = EAMTool()
    print("派工推荐:", eam.match("高压电工持证", "East_China"))
    print("无资质排除检查:", [c["name"] for c in eam.match("高压电工持证", "East_China")])
