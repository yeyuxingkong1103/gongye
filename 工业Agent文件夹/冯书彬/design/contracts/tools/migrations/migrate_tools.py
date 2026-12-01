"""MCP 工具契约版本化迁移脚本：v1.0 -> v1.1。

用途：补齐工单03-4「契约入 contracts/tools/、迁移脚本版本化」要求。
设计：class 封装、可重复执行（幂等）、输出带 changelog 的新版本契约；
      不修改 v1.0 原件，便于回滚与对比。
诚实声明：新增工具为本地代理定义（MCP_DYNAMIC_DISCOVERY_PROXY），无真实 MCP Server。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
V1 = HERE.parent / "mcp_tools_v1.json"
V11 = HERE / "mcp_tools_v1_1.json"


class ToolContractMigrator:
    """把工具契约从 v1.0 迁移到 v1.1（新增只读工具，写 changelog，版本递增）。"""

    # v1.1 新增的只读工具；字段与 v1.0 契约保持一致，供动态发现评测使用。
    NEW_TOOLS = (
        {
            "name": "eam_query_workorder_status",
            "description": "只读工具：按工单号查询 EAM 工单当前状态与流转历史，不触发任何写操作",
            "readOnly": True, "requiresApproval": False, "risk": "LOW",
            "inputSchema": {"type": "object", "required": ["workorder_id"],
                            "properties": {"workorder_id": {"type": "string"}}},
            "keywords": ["工单状态", "进度", "查工单", "流转", "闭环", "状态查询",
                         "到哪一步", "处理到哪", "工单进度", "跟踪"],
        },
        {
            "name": "scada_search_events",
            "description": "只读工具：按时间窗与告警等级检索 SCADA 活跃告警/事件",
            "readOnly": True, "requiresApproval": False, "risk": "LOW",
            "inputSchema": {"type": "object", "required": ["startDate", "endDate"],
                            "properties": {"startDate": {"type": "string"},
                                           "endDate": {"type": "string"},
                                           "alarmLevel": {"type": "integer"}}},
            "keywords": ["告警", "事件", "检索", "活跃", "报警记录", "历史告警",
                         "故障记录", "日志查询", "告警等级", "时间段"],
        },
    )

    def __init__(self, src: Path = V1, dst: Path = V11) -> None:
        """参数 src: v1.0 契约路径；dst: v1.1 输出路径（幂等覆盖）。"""
        self.src, self.dst = src, dst

    def load(self) -> dict:
        """读取 v1.0 契约并校验版本，返回字典；版本不符时抛异常。"""
        data = json.loads(self.src.read_text(encoding="utf-8"))
        if data.get("version") != "v1.0":
            raise ValueError(f"期望 v1.0 契约，实际 {data.get('version')}")
        return data

    def apply(self, data: dict) -> dict:
        """在 v1.0 副本上应用 v1.1 变更。

        参数 data: v1.0 契约字典（不被原地修改）。
        返回: v1.1 契约字典（深拷贝 + 新增工具 + changelog）。
        """
        out = json.loads(json.dumps(data, ensure_ascii=False))
        existing = {t["name"] for t in out["tools"]}
        for tool in self.NEW_TOOLS:
            if tool["name"] not in existing:
                out["tools"].append(dict(tool))
                existing.add(tool["name"])
        out["version"] = "v1.1"
        out["migrated_from"] = "v1.0"
        out["migration_script"] = "design/contracts/tools/migrations/migrate_tools.py"
        out["changelog"] = [
            {"change": "ADD_TOOL", "name": t["name"], "readOnly": t["readOnly"],
             "reason": "工单03-4 动态工具发现评测与状态查询/告警检索场景需要"}
            for t in self.NEW_TOOLS
        ]
        out["proxy"] = data.get("proxy", "") + "；v1.1 为迁移脚本生成"
        return out

    def run(self) -> dict:
        """执行迁移并写出 v1.1 契约。

        返回: 含版本号、工具数、新增数、输出路径的摘要字典。
        """
        v1 = self.load()
        v11 = self.apply(v1)
        self.dst.write_text(json.dumps(v11, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"from": "v1.0", "to": "v1.1",
                "tools_before": len(v1["tools"]), "tools_after": len(v11["tools"]),
                "added": [c["name"] for c in v11["changelog"]],
                "output": str(self.dst)}


class MigrationCli:
    """CLI 入口：执行迁移并打印 JSON 摘要，便于 CI/文档引用。"""

    @staticmethod
    def main() -> int:
        """执行 v1.0→v1.1 迁移；成功返回 0，失败返回 1。"""
        try:
            print(json.dumps(ToolContractMigrator().run(), ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1


if __name__ == "__main__":
    sys.exit(MigrationCli.main())
