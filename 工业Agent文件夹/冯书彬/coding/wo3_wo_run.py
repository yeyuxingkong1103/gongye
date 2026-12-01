"""工单03-4 主链：工单生成→ERP→审批→派工→状态机→知识飞轮→MCP 全项验收。

职责：验证六要素工单、幂等建单（重试不重复）、缺件预警+调拨草稿、
      ERP异常阻断派工、资质硬过滤、越权告警、状态机流转、快照回滚、
      MCP 工具定义与写操作审批门，产出可审计结果 JSON。
"""
import json
import tempfile
from pathlib import Path
from typing import Dict

from wo3_config import Wo3Config
from wo3_wo_schema import (WorkOrderSchema, WorkOrderStore,
                           WorkOrderGenerator)
from wo3_wo_erp import (MockERPClient, SpareAgent, Technician,
                        DispatchAgent, DataFlywheel, ToolRouter)


class WorkOrderRunner:
    """工单闭环主控（03-4 全任务编排）。"""

    def __init__(self, store: WorkOrderStore = None) -> None:
        """初始化工单存储；测试用临时 store 保证每次重跑幂等结果可复现。"""
        tmp = Path(tempfile.gettempdir()) / "wo3_workorder_test.json"
        if tmp.exists():
            tmp.unlink()  # 清空上次测试状态，避免污染审批/状态机断言
        self.store = store or WorkOrderStore(tmp)

    def run(self) -> Dict:
        """执行全部验收用例并返回汇总。"""
        diagnosis = json.loads(
            Wo3Config.AG_RESULT.read_text(encoding="utf-8"))["diagnosis_json"]
        order = WorkOrderGenerator.from_diagnosis(diagnosis)
        valid = WorkOrderSchema.validate(order)
        # 幂等：同一诊断重复提交三次
        r1 = self.store.upsert(order)
        r2 = self.store.upsert(order)
        r3 = self.store.upsert(order)
        idem = {"first_created": r1["created"],
                "duplicate_rejected": not r2["created"] and not r3["created"]}
        # ERP 备件（本地缺货 → 调拨草稿）
        erp = MockERPClient()
        spare = SpareAgent(erp)
        stock = spare.check_and_transfer("SP-INV-IGBT-03", "East_China",
                                         ["East_China", "South_China", "West_China"])
        # ERP 异常 → 阻断派工
        erp_fail = MockERPClient(fail=True)
        stock_fail = SpareAgent(erp_fail).check_and_transfer(
            "SP-INV-IGBT-03", "East_China", ["East_China", "South_China"])
        # 智能派工：资质硬过滤 + 加权评分
        dispatch = DispatchAgent(self.store)
        techs = [
            Technician("无证技师", 0.99, 0.99, 0.9, 1.0, False),
            Technician("张工", 0.95, 0.85, 0.7, 0.9, True),
            Technician("李工", 0.80, 0.90, 0.95, 1.0, True),
        ]
        rec = dispatch.recommend(techs)
        # 主管审批 + 越权拦截
        wid = order["workorder_id"]
        unauthorized = dispatch.approve_and_dispatch(wid, "技师A", "TECHNICIAN")
        approved = dispatch.approve_and_dispatch(wid, "维修主管", "SUPERVISOR")
        # 完整状态机流转（从"待创建"逐级推进）
        self.store.transition(wid, "维修中", "张工")
        self.store.transition(wid, "待审核", "张工")
        self.store.transition(wid, "已关闭", "专家")
        # 知识飞轮：回归通过发布 / 回归失败回滚
        fly = DataFlywheel()
        pub = fly.publish({"fault_code": "ERR04", "case": "维修案例新增"},
                          regression_pass=True, commit_sha="SIMULATED_SHA")
        rb = fly.publish({"fault_code": "ERR04", "case": "错误案例"},
                         regression_pass=False, commit_sha="SIMULATED_SHA2")
        # MCP 工具：只读自主 / 写操作审批 / 未授权拦截
        mcp_read = ToolRouter.call("erp_query_inventory")
        mcp_write_blocked = ToolRouter.call("eam_create_workorder", approved=False)
        mcp_write_ok = ToolRouter.call("eam_create_workorder", approved=True)
        definitions = ToolRouter.to_mcp_definitions()
        result = {
            "schema": "wo3.workorder_result/v1",
            "proxies": Wo3Config.PROXIES,
            "workorder": order,
            "schema_valid": valid,
            "idempotency": idem,
            "erp_stock": {"is_shortage": stock["is_shortage"],
                          "transfer_draft": stock["transfer_draft"],
                          "rows": stock["rows"]},
            "erp_failure": {"block_dispatch": stock_fail["block_dispatch"],
                            "reason": stock_fail["reason"]},
            "dispatch": rec,
            "approval": {"unauthorized_blocked": not unauthorized["ok"],
                         "alarm": unauthorized.get("alarm"),
                         "approved": approved["ok"],
                         "approver": approved.get("approver")},
            "state_machine": {"final_state": self.store.orders[wid]["status"],
                              "transition_count": len(self.store.state_log),
                              "states": WorkOrderSchema.STATES},
            "flywheel": {"published": pub, "rollback": rb,
                         "error_queue": fly.error_queue},
            "mcp": {"read_only_call": mcp_read,
                    "write_blocked": not mcp_write_blocked["ok"],
                    "write_approved": mcp_write_ok["ok"],
                    "tool_definitions": definitions,
                    "definition_count": len(definitions)},
        }
        Wo3Config.WO_RESULT.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return {k: result[k] for k in ("schema_valid", "idempotency", "dispatch",
                                       "approval", "state_machine", "flywheel", "mcp")}
