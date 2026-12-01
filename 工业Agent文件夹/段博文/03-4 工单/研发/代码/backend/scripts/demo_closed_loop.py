"""03-4 端到端闭环演示：建单 → ERP → 派工审批 → 反馈 → 专家审核 → 知识发布。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.workorder import get_workorder_service
from app.services.review import get_review_service
from app.models import FeedbackRequest, ExpertReviewRequest


async def main():
    diag = json.loads(Path("data/diagnosis_sample.json").read_text(encoding="utf-8"))
    svc = get_workorder_service()
    order = await svc.create_from_diagnosis(diag)
    print("1 建单:", order["workorder_no"], order["status"], "缺件草稿", len(order["transfer_drafts"]))
    print("  备件:", [(s["part_no"], s["stock_status"], s["local_stock"]) for s in order["spares"]])
    print("  推荐:", [(c["name"], c["score"]) for c in order["dispatch"]["recommended"]])
    top = order["dispatch"]["recommended"][0]["technician_id"]
    order = svc.approve_dispatch(order["workorder_id"], top, "王主管")
    print("2 派工:", order["status"], order["dispatch"]["assignee"], order["eam_workorder_no"])
    rev = get_review_service()
    order = rev.submit_feedback(order["workorder_id"], FeedbackRequest(
        actual_root_cause="IGBT 功率模块或驱动板异常",
        actual_steps=["停电验电放电挂接地线挂牌上锁", "检测 IGBT 模块", "更换模块", "空载试运行"],
        actual_spares=[{"part_no": "SP-INV-IGBT-03", "qty": 1}],
        actual_hours=2.5, trial_run_result="空载试运行 30 分钟，电流 96A、温度 68℃，正常",
        photos=["IMG_001.jpg", "IMG_002.jpg"], technician_feedback="建议每季度清理柜内滤网"))
    print("3 反馈:", order["status"])
    result = rev.expert_review(order["workorder_id"], ExpertReviewRequest(
        decision="approve", reviewer="李专家", comment="根因明确，步骤完整，同意归档"))
    print("4 审核:", result["order"]["status"], "知识:", result["knowledge"].get("status"), result["knowledge"].get("version"))
    if result["knowledge"].get("status") == "PUBLISHED":
        print("  案例:", result["knowledge"]["case"]["case_id"], "回归:", result["knowledge"]["regression"])


asyncio.run(main())
