"""统一工具路由层（工单03-4 任务6）：MCP 动态发现 + 权限分级 + 审批门禁。

对比两种工具调用方式：
  - 硬编码 Function Calling：按意图写死工具映射（graph.py 节点直调）
  - MCP 动态发现：router.list_tools() 广播工具三要素，由选择器按描述动态选工具

写操作（create_workorder / advance_workorder）声明 requiresApproval=true，
在应用层强制人工审批门禁：未审批一律返回结构化拦截错误，不执行写操作。
所有工具调用记录 trace（供 Tool Selection Accuracy 评测与全链路审计）。
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

# 工单03-4 项6：工具权限分级。只读工具可自主调用；写操作须人工审批。
READ_ONLY = {"diagnose", "retrieve", "query_spare", "query_workorder", "fetch_scada"}
WRITE_TOOLS = {"create_workorder", "advance_workorder"}


def _load_contract(name: str) -> dict | None:
    """从 contracts/tools/<name>.json 读取工具契约（name/description/requires_approval/input_schema）。"""
    import os

    from industrial_diag.config import settings
    base = os.path.join(str(settings.project_root), "contracts", "tools")
    path = os.path.join(base, f"{name}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class ToolRouter:
    """统一工具路由：动态发现 + 选择 + 审批门禁 + 校验 + 执行 + 轨迹。"""

    def __init__(self) -> None:
        from industrial_diag.mcp.server import _TOOLS
        self._tools = _TOOLS
        self.call_log: list[dict] = []  # 工具调用轨迹（选择/执行/审批/错误）

    # ---------- 动态发现 ----------
    def list_tools(self) -> list[dict]:
        """MCP 动态发现视图：返回所有工具的 name/description/inputSchema/requiresApproval。"""
        out = []
        for name, meta in self._tools.items():
            contract = _load_contract(name) or {}
            out.append({
                "name": name,
                "description": meta["desc"],
                "inputSchema": contract.get("input_schema", meta["schema"]),
                "requiresApproval": bool(meta.get("requires_approval", False)),
                "permission": "read_only" if name in READ_ONLY else "write",
            })
        return out

    # ---------- 动态选择（模拟 LLM 按描述选工具；真实模式可替换为 LLM 选择器）----------
    def select_tool(self, query: str) -> dict:
        """根据 query 关键词与工具描述动态选择工具。返回 {tool, confidence, reason}。"""
        q = (query or "").lower()
        scored: list[tuple[str, float, str]] = []
        for t in self.list_tools():
            score = 0.0
            reason = []
            # 关键词命中（工具名 / 描述中的业务词）
            kw_map = {
                "create_workorder": ["创建工单", "建单", "生成工单", "生成EAM工单", "创建成维修工单", "派工"],
                "advance_workorder": ["推进", "推进到", "接单", "完工", "归档", "验收", "状态推进"],
                "query_workorder": ["查工单", "工单详情", "工单状态", "详情和当前状态", "什么状态", "查一下工单"],
                "query_spare": ["备件", "库存", "物料", "缺件", "调拨", "还有多少"],
                "fetch_scada": ["scada", "测点", "实时", "电流", "电压", "温度", "拉取"],
                "retrieve": ["检索", "知识", "历史案例", "案例", "资料", "查一下", "处理方案", "规范"],
                "diagnose": ["诊断", "故障", "根因", "原因", "怎么修", "err", "跳", "报警"],
            }
            for kw in kw_map.get(t["name"], []):
                if kw.lower() in q:
                    # 更长的关键词（更具体）权重更高，鼓励精确匹配
                    score += 1.0 + 0.05 * len(kw)
                    reason.append(kw)
            if t["name"] in q:
                score += 0.5
            if score > 0:
                scored.append((t["name"], score, ",".join(reason)))
        if not scored:
            return {"tool": "diagnose", "confidence": 0.3, "reason": "无关键词命中，默认诊断"}
        scored.sort(key=lambda x: x[1], reverse=True)
        name, score, reason = scored[0]
        total = sum(s for _, s, _ in scored)
        conf = round(min(score / total if total else 0.0, 1.0), 3)
        return {"tool": name, "confidence": conf, "reason": f"命中关键词:{reason}"}

    # ---------- 硬编码路由（对比基线）----------
    @staticmethod
    def hardcoded_route(intent: str) -> str:
        """硬编码 Function Calling 映射（graph.py 的做法），作为对比基线。"""
        return {
            "diagnose": "diagnose", "fault": "diagnose",
            "spare": "query_spare", "inventory": "query_spare",
            "workorder": "create_workorder", "dispatch": "create_workorder",
            "scada": "fetch_scada", "retrieve": "retrieve",
        }.get(intent, "diagnose")

    # ---------- 审批门禁 + 执行 ----------
    def invoke(self, name: str, args: dict | None = None, *,
               approved_by: str | None = None, approval_token: str | None = None) -> dict:
        """调用工具：Schema 校验 → 审批门禁 → 执行 → 结构化错误/结果，全程记录 trace。"""
        args = args or {}
        meta = self._tools.get(name)
        trace: dict[str, Any] = {"call_id": uuid.uuid4().hex[:8], "tool": name,
                                 "ts": time.time(), "args_keys": sorted(args.keys())}
        if meta is None:
            trace.update(status="error", error="UNKNOWN_TOOL")
            self.call_log.append(trace)
            return {"ok": False, "error": "UNKNOWN_TOOL", "tool": name}

        requires_approval = bool(meta.get("requires_approval", False))
        trace["requires_approval"] = requires_approval

        # 1) 入参 Schema 校验（缺失必填 → 结构化错误，不抛堆栈）
        contract = _load_contract(name) or {}
        schema = contract.get("input_schema", meta.get("schema", {}))
        required = schema.get("required", []) if isinstance(schema, dict) else []
        missing = [k for k in required if k not in args or args[k] in (None, "")]
        if missing:
            trace.update(status="error", error="SCHEMA_VALIDATION_FAILED", missing=missing)
            self.call_log.append(trace)
            return {"ok": False, "error": "SCHEMA_VALIDATION_FAILED",
                    "missing": missing, "tool": name}

        # 2) 审批门禁：写操作未审批 → 拦截，不执行
        if requires_approval and not (approved_by or approval_token):
            trace.update(status="blocked", error="APPROVAL_REQUIRED",
                         approved_by=None)
            self.call_log.append(trace)
            logger.warning("工具调用被审批门禁拦截 tool=%s call_id=%s", name, trace["call_id"])
            return {"ok": False, "blocked": True, "error": "APPROVAL_REQUIRED",
                    "tool": name, "message": "写操作须经维修主管审批（Human-in-the-loop），未审批不得执行",
                    "approval_flow": "主管确认 → 传入 approved_by 或 approval_token 后重试"}

        # 3) 执行（捕获异常 → 结构化错误，不泄漏堆栈）
        try:
            result = meta["fn"](**args)
            trace.update(status="ok", approved_by=approved_by)
            self.call_log.append(trace)
            return {"ok": True, "tool": name, "result": result,
                    "approved_by": approved_by, "requires_approval": requires_approval}
        except Exception as e:  # noqa: BLE001
            trace.update(status="error", error="EXECUTION_ERROR",
                         error_type=type(e).__name__)
            self.call_log.append(trace)
            logger.exception("工具执行异常 tool=%s", name)
            return {"ok": False, "error": "EXECUTION_ERROR",
                    "error_type": type(e).__name__, "tool": name}


def get_router() -> ToolRouter:
    """单例路由（进程内复用工具注册表与调用轨迹）。"""
    global _router
    try:
        return _router  # type: ignore
    except NameError:
        pass
    _router = ToolRouter()
    return _router
