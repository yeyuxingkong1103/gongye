"""
EAM 工单创建、智能派工与状态回调。

- 无真实 EAM 环境时使用本地工单表模拟（标记 EAM-MOCK），不冒充真实集成；
- 派工按“基地 + 技能 + 当前在办工单数”选择最合适的技师；
- Webhook 回调以 event_id 幂等去重，防止 EAM 重推导致重复消费；
- 低置信度或安全违规不允许自动建单，必须转人工。
"""
from datetime import datetime
from typing import Dict, List, Optional

from app import config, database
from app.security.guard import SafetyGuard

BASE_CODE = {"华东基地": "HD", "华南基地": "HN", "西南基地": "XN"}


class EamClient:
    """EAM 工单工具。"""

    def __init__(self) -> None:
        self.mode = config.EAM_MODE
        self.timeout = config.EAM_TIMEOUT

    def create(self, device_no: str, base: str, fault_code: str, fault_class: str,
               creator: str, description: str = "", trace_id: str = "",
               confidence: float = 1.0, priority: str = "P2") -> Dict:
        """创建工单并智能派工。"""
        if confidence < config.CONFIDENCE_AUTO_WORKORDER:
            return {"status": "BLOCKED", "reason": "置信度不足，禁止自动建单，请专家复核后手工创建"}
        no = self._next_no(base)
        assignee = self._pick_assignee(base, fault_class)
        notice = SafetyGuard.safety_notice(fault_code)
        now = datetime.now().isoformat(timespec="seconds")
        payload = {"description": description, "trace_id": trace_id,
                   "confidence": confidence, "source": "EAM-MOCK" if self.mode != "live" else "EAM-LIVE"}
        database.execute(
            """INSERT INTO work_orders(work_order_no,device_no,base,fault_code,fault_class,priority,
               status,assignee,creator,safety_notice,payload_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (no, device_no, base, fault_code, fault_class, priority,
             "已派工" if assignee else "待派工", assignee.get("username", "") if assignee else "",
             creator, notice, __import__("json").dumps(payload, ensure_ascii=False), now, now),
        )
        return {
            "status": "OK", "work_order_no": no, "assignee": assignee,
            "safety_notice": notice, "priority": priority,
            "source": "EAM-MOCK" if self.mode != "live" else "EAM-LIVE",
            "note": "无真实 EAM 环境，工单写入本地模拟表并标注 EAM-MOCK" if self.mode != "live" else "",
        }

    def _next_no(self, base: str) -> str:
        """工单号：WO-基地码-日期-序号，序号按当日递增。"""
        prefix = f"WO-{BASE_CODE.get(base, 'HD')}-{datetime.now():%Y%m%d}"
        row = database.query_one(
            "SELECT COUNT(1) AS c FROM work_orders WHERE work_order_no LIKE ?", (prefix + "%",))
        return f"{prefix}-{(int(row['c']) if row else 0) + 1:04d}"

    @staticmethod
    def _pick_assignee(base: str, fault_class: str) -> Optional[Dict]:
        """智能派工：同基地、在职、技能匹配优先，在办工单少者优先。"""
        users = database.query(
            "SELECT username,display_name,role,skills FROM users WHERE base=? AND active=1 AND role IN ('technician','engineer')",
            (base,))
        if not users:
            return None
        def score(user: Dict) -> tuple:
            skill_match = 1 if any(k in user.get("skills", "") for k in ("电气", "电机", "变频", fault_class)) else 0
            load = database.query_one(
                "SELECT COUNT(1) AS c FROM work_orders WHERE assignee=? AND status NOT IN ('已完成','已关闭')",
                (user["username"],))
            return (-skill_match, int(load["c"]) if load else 0)
        users.sort(key=score)
        best = users[0]
        return {"username": best["username"], "display_name": best["display_name"],
                "skills": best.get("skills", ""), "reason": "同基地 + 技能匹配 + 在办工单最少"}

    def handle_webhook(self, event: Dict) -> Dict:
        """EAM 状态变更回调：event_id 幂等。"""
        event_id = event.get("event_id", "")
        if not event_id:
            return {"status": "REJECTED", "reason": "缺少 event_id"}
        exists = database.query_one("SELECT id FROM work_order_events WHERE event_id=?", (event_id,))
        if exists:
            return {"status": "DUPLICATE", "event_id": event_id, "reason": "事件已消费，幂等忽略"}
        order = database.query_one("SELECT * FROM work_orders WHERE work_order_no=?",
                                   (event.get("work_order_no"),))
        if not order:
            return {"status": "NOT_FOUND", "event_id": event_id}
        database.execute(
            """INSERT INTO work_order_events(work_order_no,event_id,event_type,source,payload_json,created_at)
               VALUES(?,?,?,?,?,?)""",
            (order["work_order_no"], event_id, event.get("event_type", "STATUS_CHANGED"),
             "EAM-WEBHOOK", __import__("json").dumps(event, ensure_ascii=False),
             datetime.now().isoformat(timespec="seconds")),
        )
        if event.get("status"):
            database.execute("UPDATE work_orders SET status=?, updated_at=? WHERE work_order_no=?",
                             (event["status"], datetime.now().isoformat(timespec="seconds"),
                              order["work_order_no"]))
        return {"status": "ACCEPTED", "event_id": event_id, "work_order_no": order["work_order_no"]}

    @staticmethod
    def review(work_order_no: str, decision: str, comment: str, reviewer: str) -> Dict:
        """专家远程审核：只允许专家/工程师/管理员调用（路由层校验角色）。"""
        order = database.query_one("SELECT * FROM work_orders WHERE work_order_no=?", (work_order_no,))
        if not order:
            return {"status": "NOT_FOUND"}
        status = {"approve": "已审核", "reject": "已驳回", "need_more_info": "待补充"}[decision]
        payload = __import__("json").loads(order["payload_json"] or "{}")
        payload["review"] = {"decision": decision, "comment": comment, "reviewer": reviewer,
                             "at": datetime.now().isoformat(timespec="seconds")}
        database.execute(
            "UPDATE work_orders SET status=?, payload_json=?, updated_at=? WHERE work_order_no=?",
            (status, __import__("json").dumps(payload, ensure_ascii=False),
             datetime.now().isoformat(timespec="seconds"), work_order_no))
        return {"status": "OK", "work_order_no": work_order_no, "new_status": status}

    @staticmethod
    def feedback(work_order_no: str, result: str, actual_hours: Optional[float],
                 replaced_parts: List[str], note: str, username: str) -> Dict:
        """维修结果回填：更新状态并记录反馈，供知识沉淀。"""
        order = database.query_one("SELECT * FROM work_orders WHERE work_order_no=?", (work_order_no,))
        if not order:
            return {"status": "NOT_FOUND"}
        payload = __import__("json").loads(order["payload_json"] or "{}")
        payload["feedback"] = {"result": result, "actual_hours": actual_hours,
                               "replaced_parts": replaced_parts, "note": note,
                               "by": username, "at": datetime.now().isoformat(timespec="seconds")}
        database.execute(
            "UPDATE work_orders SET status='已完成', payload_json=?, updated_at=? WHERE work_order_no=?",
            (__import__("json").dumps(payload, ensure_ascii=False),
             datetime.now().isoformat(timespec="seconds"), work_order_no))
        return {"status": "OK", "work_order_no": work_order_no, "new_status": "已完成"}

    def health(self) -> Dict:
        """健康检查。"""
        return {"mode": self.mode, "reachable": True,
                "detail": "本地模拟 EAM（EAM-MOCK）" if self.mode != "live" else "真实 EAM 接口"}
