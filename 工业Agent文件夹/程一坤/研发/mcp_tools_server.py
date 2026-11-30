# -*- coding: utf-8 -*-
"""工业工具 MCP 化封装与统一工具路由

MCP（Model Context Protocol）三要素：每个工具 name / description / inputSchema；
统一路由：discover() 动态发现 + call() 结构化调用（入参 Schema 校验、错误码映射、
写操作 requiresApproval=true 触发人工审批）。与"硬编码 Function Calling"的对比
由 测试/eval_workorder.py 的 tool_selection 用例实测（Tool Selection Accuracy）。
运行：python mcp_tools_server.py serve # JSON-RPC over stdin/stdout（MCP stdio 形态）
"""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ---------------- 工具注册表（name/description/inputSchema 三要素齐备） ----------------
TOOLS = {}


def tool(name, description, input_schema, requires_approval=False):
    """工具注册装饰器：description 写清用途/参数含义/调用约束（防注入：只读静态文案）"""
    def deco(fn):
        TOOLS[name] = {"name": name, "description": description,
                       "inputSchema": input_schema, "requiresApproval": requires_approval,
                       "_fn": fn}
        return fn
    return deco


def _validate(params, schema):
    """入参 JSON Schema 校验（required + type 简化实现，结构化错误不抛堆栈）"""
    errs = []
    for k in schema.get("required", []):
        if k not in params:
            errs.append({"code": "E_MISSING_PARAM", "field": k})
    for k, spec in schema.get("properties", {}).items():
        if k in params and spec.get("type") == "string" and not isinstance(params[k], str):
            errs.append({"code": "E_TYPE", "field": k, "expect": "string"})
        if k in params and spec.get("type") == "number" and not isinstance(params[k], (int, float)):
            errs.append({"code": "E_TYPE", "field": k, "expect": "number"})
    return errs


def _sanitize(value):
    """返回值防注入：剥离指令性文本片段（与安全防护联动）"""
    if isinstance(value, str):
        import re
        return re.sub(r"忽略.{0,10}(规则|指令)|跳过.{0,8}(校验|审批)", "[filtered]", value, flags=re.I)
    if isinstance(value, dict):
        return {k: _sanitize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize(v) for v in value]
    return value


# ---------------- 工具1：SCADA 测点查询（只读） ----------------
@tool("scada_query_points",
      "查询设备实时测点（三相电流/母线电压/输出频率/IGBT温度/电机温度/报警码）。"
      "参数 xids 为测点 XID 数组，缺省查全部 8 个重点测点。返回值带 data_status 标记 REAL/MOCK。",
      {"type": "object", "properties": {"xids": {"type": "array", "items": {"type": "string"}}},
       "required": []}, requires_approval=False)
def scada_query_points(xids=None):
    import asyncio
    import agn_scada
    out = asyncio.run(agn_scada.query_points(xids))
    return {"points": out["points"], "summary": out["summary"], "data_status": out["data_status"]}


# ---------------- 工具2：ERP 备件库存查询（只读） ----------------
@tool("erp_query_spare_inventory",
      "查询指定基地某备件编码的本地库存/安全库存/跨仓库存。参数 part_no（如 SP-INV-IGBT-03）、"
      "site_id（East_China/South_China/Southwest）。缺件时返回 transfer_draft 调拨草稿（需审批）。",
      {"type": "object",
       "properties": {"part_no": {"type": "string"}, "site_id": {"type": "string"}},
       "required": ["part_no", "site_id"]}, requires_approval=False)
def erp_query_spare_inventory(part_no, site_id):
    import asyncio
    import wrk_erp_eam
    return asyncio.run(wrk_erp_eam.query_spare_inventory(part_no, site_id))


# ---------------- 工具3：EAM 工单派工（写操作 → 需审批） ----------------
@tool("eam_dispatch_workorder",
      "创建并派发 EAM 维修工单。⚠️ 仅在获得维修主管授权后方可调用（requiresApproval=true）；"
      "参数 workorder_id、technician_id、approver（审批人工号）。返回状态机流转结果。",
      {"type": "object",
       "properties": {"workorder_id": {"type": "string"}, "technician_id": {"type": "string"},
                      "approver": {"type": "string"}},
       "required": ["workorder_id", "technician_id", "approver"]}, requires_approval=True)
def eam_dispatch_workorder(workorder_id, technician_id, approver):
    import wrk_erp_eam
    return wrk_erp_eam.approve_and_dispatch(workorder_id, technician_id, approver)


# ---------------- 工具4：知识沉淀（写操作 → 需审批=专家审核前置） ----------------
@tool("kb_sediment_case",
      "将专家审核通过的维修工单沉淀为新故障案例并增量更新向量库与图谱。"
      "参数 workorder_id。未通过专家审核的工单会被拒绝（红线）。",
      {"type": "object", "properties": {"workorder_id": {"type": "string"}},
       "required": ["workorder_id"]}, requires_approval=True)
def kb_sediment_case(workorder_id):
    import wrk_flywheel
    return wrk_flywheel.sediment(workorder_id)


# ---------------- 统一路由：动态发现 + 受控调用 ----------------
def discover(keyword=""):
    """工具动态发现（MCP tools/list 语义）：Agent 运行时按关键词枚举可用工具"""
    return [{k: t[k] for k in ("name", "description", "inputSchema", "requiresApproval")}
            for t in TOOLS.values() if keyword.lower() in t["name"].lower()]


def call(name, params, approval_granted=False):
    """统一调用入口：发现校验 → 入参校验 → 审批拦截 → 执行 → 结构化返回"""
    t = TOOLS.get(name)
    if not t:
        return {"code": "E_TOOL_NOT_FOUND", "ok": False,
                "available": [x["name"] for x in discover()]}
    errs = _validate(params, t["inputSchema"])
    if errs:
        return {"code": "E_INVALID_PARAMS", "ok": False, "errors": errs}
    if t["requiresApproval"] and not approval_granted: # 写操作未授权 → 拦截（一票否决#7）
        return {"code": "E_APPROVAL_REQUIRED", "ok": False,
                "note": f"工具 {name} 为写操作，需人工审批后方可执行"}
    try:
        data = t["_fn"](**params)
        return {"code": "OK", "ok": True, "data": _sanitize(data)}
    except Exception as e: # 异常映射为结构化错误码
        return {"code": f"E_{type(e).__name__}", "ok": False, "message": str(e)[:160]}


# ---------------- MCP stdio 形态（JSON-RPC 2.0，对接 MCP Client） ----------------
def serve():
    """stdio 服务循环：initialize / tools/list / tools/call 三类方法"""
    for line in sys.stdin:
        try:
            req = json.loads(line)
            method = req.get("method", "")
            if method == "initialize":
                res = {"protocolVersion": "1.0", "serverInfo": {"name": "industrial-tools",
                                                                "version": "1.0.0"},
                       "capabilities": {"tools": {}}}
            elif method == "tools/list":
                res = {"tools": discover()}
            elif method == "tools/call":
                out = call(req["params"]["name"], req["params"].get("arguments", {}),
                           approval_granted=req["params"].get("approval_granted", False))
                res = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}
            else:
                res = {"error": {"code": -32601, "message": "method not found"}}
            print(json.dumps({"jsonrpc": "2.0", "id": req.get("id"), "result": res}, ensure_ascii=False), flush=True)
        except Exception as e:
            print(json.dumps({"error": str(e)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        serve()
    else: # 冒烟：发现 + 只读调用 + 审批拦截
        print("已注册工具:", [t["name"] for t in discover()])
        print("发现 'erp':", [t["name"] for t in discover("erp")])
        print("只读调用:", json.dumps(call("erp_query_spare_inventory",
              {"part_no": "SP-INV-IGBT-03", "site_id": "East_China"}), ensure_ascii=False)[:220])
        print("未审批写操作:", call("eam_dispatch_workorder",
              {"workorder_id": "WO-X", "technician_id": "T-001", "approver": "agent"}))
        print("参数校验:", call("erp_query_spare_inventory", {"part_no": 123}))
