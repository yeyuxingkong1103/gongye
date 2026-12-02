# 工具契约（contracts/tools/）

工单03-4 工程化要求：ERP/EAM/SCADA 工具的接口契约（工具名、参数 Schema、返回 Schema、权限声明）
纳入 Git 管理；契约版本号与代码 Commit 关联，变更须 PR 评审。

- 每个契约文件对应 `wo03-4/src/mcp.py::TOOLS` 中的一个工具。
- `permissions.requires_approval=true` 的工具必须走 Human-in-the-loop，由 MCP Server 的
  `_approval=true` + 主管 `_user` 放行，并在 `wo03-4_state.json::alerts` 留痕。
- `contract_version` 与 `mcp_server_version` 独立演进；工具 Schema 变更须同步更新 Agent 侧路由配置
  （`wo03-4/src/mcp.py`）与测试，禁止只改一端。
- 校验：`pytest wo03-4/tests/test_wo03-4_mcp_contracts.py` 会逐字段比对契约与运行时工具定义。
