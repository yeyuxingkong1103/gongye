# MCP 工具契约版本记录

> 记录日期：2026-11-30（P0 工程化合规补齐）
> 迁移脚本：`migrate_tools.py`（class 封装、幂等、输出 changelog，不修改上一版本原件）

## 一、版本线

| 版本 | 文件 | 工具数 | 变更 | 关联提交 |
|---|---|---|---|---|
| v1.0 | `../mcp_tools_v1.json` | 5 | 初始契约：SCADA 读测点、ERP 查库存、EAM 建单、ERP 扣减、ERP 跨仓调拨 | 工单03-4 原始实现 `a082345` |
| v1.1 | `mcp_tools_v1_1.json` | 7 | 新增 2 个只读工具：`eam_query_workorder_status`、`scada_search_events` | P0 迁移脚本真实生成 |

## 二、v1.0 → v1.1 变更清单

| # | 类型 | 工具 | 读写 | 需审批 | 原因 |
|---|---|---|---|---|---|
| 1 | ADD_TOOL | `eam_query_workorder_status` | 只读 | 否 | 工单状态查询/进度跟踪场景，原契约只有"建单"无"查单" |
| 2 | ADD_TOOL | `scada_search_events` | 只读 | 否 | 活跃告警/历史故障记录检索场景，与 `scada_api_contracts.json` 的 `EVENT_SEARCH` 端点对齐 |

**兼容性**：v1.1 仅追加只读工具，不修改也不删除 v1.0 的任何工具定义，
`inputSchema` 向后兼容；依赖 v1.0 工具名的调用方无需改动。

## 三、执行与验证

```bash
python design/contracts/tools/migrations/migrate_tools.py
```

真实执行输出（P0 当天）：

```json
{
  "from": "v1.0",
  "to": "v1.1",
  "tools_before": 5,
  "tools_after": 7,
  "added": ["eam_query_workorder_status", "scada_search_events"],
  "output": "...\\mcp_tools_v1_1.json"
}
```

幂等性：脚本每次从 v1.0 原件重新生成，`apply()` 按工具名去重，重复执行结果一致。

## 四、回滚方式

v1.0 原件 `../mcp_tools_v1.json` 从不被脚本改写；回滚只需删除 v1.1 产物，
或把消费方（评测脚本）的契约路径指回 v1.0。无需数据迁移，无副作用。

## 五、与工单03-4 要求的对应

| 工单要求 | 落地情况 |
|---|---|
| 契约入 `contracts/tools/` | ✅ 本目录 |
| MCP 独立版本线 | ✅ v1.0 / v1.1 两份契约 + 版本记录 |
| 迁移脚本版本化 | ✅ `migrate_tools.py` 带版本号、changelog、幂等、可回滚 |
| Tool Selection Accuracy 对比报告 | ✅ `design/工单03-4-MCP工具选择准确率对比报告.md`（基于 v1.0/v1.1 真实评测） |

> 所有工具均为本地代理定义，无真实 MCP Server / ERP / EAM 实例，见目录 README 第五节。
