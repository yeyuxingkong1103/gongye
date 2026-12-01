# -*- coding: utf-8 -*-
"""工单闭环演示：幂等、状态机、审核、ERP 降级、MCP。"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from src.workorder import Store, idem_key, WorkOrder, IllegalTransition, state_machine
from src.erp import query_stock
from src.eam import dispatch, reconcile
from src.review import risk_level
from src.flywheel import Flywheel
from src.mcp_server import handle, TOOLS


def main():
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    store = Store()
    payload = {"order_no": "WO-20261127-0001", "session_id": "S-20261127-0033",
               "asset_id": "EQ-PORT-CRANE-03", "fault_code": "ERR04", "priority": "P2",
               "safety_brief": "高压作业：停电、验电、放电、装设接地线、挂牌上锁",
               "spare_parts": [{"material_no": "SP-INV-IGBT-03", "qty": 1}],
               "assignee_group": "电气一班"}
    wo1, dup1 = store.create(payload)
    wo2, dup2 = store.create(dict(payload))
    wo3, dup3 = store.create(dict(payload))
    erp = query_stock("SP-INV-IGBT-03")
    erp_stale = query_stock("SP-INV-IGBT-03", fail=True)
    risk = risk_level(high_voltage=True, confidence=0.86)
    store.transit(wo1.order_no, "待派工")
    receipt = dispatch(wo1)
    store.transit(wo1.order_no, "待接单")
    reconcile_info = reconcile(wo1.order_no)
    illegal = None
    try:
        store.transit(wo1.order_no, "已关闭")
    except IllegalTransition as e:
        illegal = str(e)
    fw = Flywheel()
    fw.submit({"case": "ERR04 IGBT 更换后复测通过", "asset_id": "EQ-PORT-CRANE-03"})
    fw.review(0, ["engineer-a", "engineer-b"], approve=True)
    fw.merge(0)
    fw.rollback()
    mcp = {"tools": handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"],
           "call_equipment": json.loads(handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                "params": {"name": "query_equipment",
                                                           "arguments": {"asset_id": "EQ-PORT-CRANE-03"}}})["result"]["content"][0]["text"]),
           "bad_params": handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                 "params": {"name": "dispatch_order", "arguments": {}}})}
    report = {"order": wo1.model_dump(), "idempotency": {"attempts": 3, "unique_orders": len(store.orders),
                                                         "duplicated": [dup2, dup3]},
              "erp": {"normal": erp, "degraded": erp_stale},
              "eam": {"receipt": receipt, "reconcile": reconcile_info},
              "review": risk, "illegal_transition": illegal,
              "flywheel": {"stats": fw.stats(), "rolled_back": fw.stats()["live"] == 0},
              "audit": store.audit}
    (out / "workorder.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "state_machine.json").write_text(json.dumps(state_machine(), ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "idempotency_test.json").write_text(json.dumps(report["idempotency"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "mcp_tools.json").write_text(json.dumps(
        {"tools": TOOLS, "tools_list": mcp["tools"], "call_equipment": mcp["call_equipment"],
         "bad_params": mcp["bad_params"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "eam_receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print("orders", len(store.orders), "receipt", receipt["receipt_no"], "illegal", illegal,
          "mcp_tools", len(TOOLS))


if __name__ == "__main__":
    main()
