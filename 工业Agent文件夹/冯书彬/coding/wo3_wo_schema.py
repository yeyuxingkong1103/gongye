"""工单03-4 任务1：标准化工单 Schema + 智能生成 + 幂等存储 + 状态机。

职责：承接 03-3 诊断 JSON，映射 EAM 工单六要素，生成唯一工单号，
      校验必填字段；以工单号唯一键幂等建单（重试不重复）；
      显式状态机（待创建→待审批→已派工→维修中→待审核→已关闭）+ 状态变更留痕。
说明：MySQL 主数据/Redis 队列/MongoDB 全文用 JSON 文件分层代理。
"""
import copy
import json
import time
from pathlib import Path
from typing import Dict, List

from wo3_config import Wo3Config


class WorkOrderSchema:
    """标准 EAM 工单六要素结构定义与校验。"""

    REQUIRED = ("workorder_id", "device_id", "fault_type", "status",
                "confidence_score", "repair_steps", "required_spares",
                "estimated_hours", "urgency_level")

    STATES = ("待创建", "待审批", "已派工", "维修中", "待审核", "已关闭")

    @classmethod
    def validate(cls, order: Dict) -> Dict:
        """校验必填字段与数据类型，缺证据/安全校验失败须拦截。"""
        missing = [k for k in cls.REQUIRED if k not in order or order[k] in (None, "")]
        if order.get("evidence_sources") == []:
            missing.append("evidence_sources(证据缺失)")
        if order.get("safety_check", {}).get("passed") is False:
            missing.append("safety_check(安全校验失败)")
        return {"valid": not missing, "missing": missing}

    @classmethod
    def generate_id(cls, device_id: str, diagnosis: Dict) -> str:
        """幂等工单号：设备+故障码+日期+诊断指纹（同诊断重试号一致）。"""
        import hashlib
        fp = hashlib.md5(json.dumps(
            {"device": device_id, "code": diagnosis.get("fault_classification", {})
             .get("fault_code", ""), "root": diagnosis.get("root_cause", [])},
            ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:6]
        date = time.strftime("%Y%m%d")
        return f"WO-{date}-{device_id[-3:]}-{fp.upper()}"


class WorkOrderStore:
    """分层存储代理 + 幂等写入 + 状态变更日志。"""

    def __init__(self, path: Path = None) -> None:
        """初始化工单存储文件。"""
        self.path = path or Wo3Config.DATA / "wo3_workorders.json"
        self.orders: Dict[str, Dict] = {}
        self.state_log: List[Dict] = []
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.orders = data.get("orders", {})
            self.state_log = data.get("state_log", [])

    def exists(self, workorder_id: str) -> bool:
        """幂等检查：工单号已存在则不重复创建。"""
        return workorder_id in self.orders

    def upsert(self, order: Dict) -> Dict:
        """幂等写入（工单号唯一键）；重复提交返回 existing=True。"""
        wid = order["workorder_id"]
        if self.exists(wid):
            return {"created": False, "existing": True, "workorder_id": wid}
        self.orders[wid] = copy.deepcopy(order)
        self.state_log.append({"workorder_id": wid, "from": None,
                               "to": order["status"], "operator": "AGENT",
                               "ts": time.time()})
        self._flush()
        return {"created": True, "existing": False, "workorder_id": wid}

    def transition(self, wid: str, new_status: str, operator: str) -> Dict:
        """显式状态机流转（非法跳转拒绝），记录变更前后值与操作人。"""
        order = self.orders.get(wid)
        if not order:
            return {"ok": False, "reason": "ORDER_NOT_FOUND"}
        old = order["status"]
        try:
            idx_old = WorkOrderSchema.STATES.index(old)
            idx_new = WorkOrderSchema.STATES.index(new_status)
        except ValueError:
            return {"ok": False, "reason": "INVALID_STATE"}
        if idx_new != idx_old + 1:
            return {"ok": False, "reason": "ILLEGAL_TRANSITION",
                    "from": old, "to": new_status}
        order["status"] = new_status
        self.state_log.append({"workorder_id": wid, "from": old,
                               "to": new_status, "operator": operator,
                               "ts": time.time()})
        self._flush()
        return {"ok": True, "from": old, "to": new_status, "operator": operator}

    def _flush(self) -> None:
        """持久化分层存储代理文件。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "layers": {
                "mysql_ledger": "JSON_PROXY: workorder_id/device/status/hours",
                "redis_queue": "JSON_PROXY: dispatch queue + status cache",
                "mongo_document": "JSON_PROXY: full order + execution log",
            },
            "orders": self.orders, "state_log": self.state_log,
        }, ensure_ascii=False, indent=2), encoding="utf-8")


class WorkOrderGenerator:
    """诊断 JSON → EAM 工单字段映射与生成。"""

    @staticmethod
    def from_diagnosis(diagnosis: Dict) -> Dict:
        """六要素映射（自动承接置信度/知识来源/安全步骤/备件/工时）。"""
        fc = diagnosis.get("fault_classification", {})
        spares = diagnosis.get("required_spares", [])
        return {
            "workorder_id": WorkOrderSchema.generate_id(
                fc.get("device_id", "EQ-UNKNOWN"), diagnosis),
            "device_id": fc.get("device_id", ""),
            "base": "华东" if "PORT" in fc.get("device_id", "") else "待确认",
            "fault_type": fc.get("fault_type", ""),
            "fault_code": fc.get("fault_code", ""),
            "status": "待创建",
            "confidence_score": diagnosis.get("confidence_score", 0),
            "evidence_sources": diagnosis.get("evidence_sources", []),
            "repair_steps": diagnosis.get("repair_steps_with_safety", []),
            "required_spares": spares,
            "estimated_hours": diagnosis.get("estimated_hours_and_level", {})
            .get("estimated_hours", 0),
            "urgency_level": diagnosis.get("estimated_hours_and_level", {})
            .get("urgency_level", "P2"),
            "safety_check": diagnosis.get("safety_check", {}),
            "created_at": time.time(),
        }
