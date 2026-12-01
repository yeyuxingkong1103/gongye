# contracts/tools/ — 外部系统工具契约目录

> 建立日期：2026-11-30（P0 工程化合规补齐，对应核查报告 B4）
> 依据：工单03-4「契约入 `contracts/tools/`、MCP 独立版本线、迁移脚本版本化」。

## 一、目录内容

| 文件 | 作用 | 来源 |
|---|---|---|
| `mcp_tools_v1.json` | MCP 工具契约 v1.0：5 个工具（name/description/inputSchema/readOnly/requiresApproval/keywords/risk） | `coding/wo3_wo_erp.py::ToolRouter.TOOLS` 源码级提取；inputSchema 按 `MockERPClient`/`SpareAgent`/`DispatchAgent` 真实参数补全 |
| `scada_rest_v1.json` | Scada-LTS REST 契约 v1.0：2 个核心端点 + 认证方式 + 4 条源码纠错 | `design/scada_api_contracts.json`（工单01 源码级核对产物） |
| `migrations/migrate_tools.py` | 版本化迁移脚本 v1.0→v1.1（class 封装、幂等、带 changelog） | P0 新增 |
| `migrations/mcp_tools_v1_1.json` | 迁移脚本**真实执行**生成的 v1.1 契约（7 个工具） | 迁移脚本产物 |
| `migrations/VERSIONS.md` | 版本记录、回滚方式、变更清单 | P0 新增 |

## 二、工具清单与审批策略

| 工具 | 读写 | 需审批 | 风险 | v1.0 | v1.1 |
|---|---|---|---|---|---|
| `scada_get_point` | 只读 | 否 | LOW | ✅ | ✅ |
| `erp_query_inventory` | 只读 | 否 | LOW | ✅ | ✅ |
| `eam_create_workorder` | 写 | **是** | HIGH | ✅ | ✅ |
| `erp_deduct_stock` | 写 | **是** | HIGH | ✅ | ✅ |
| `erp_cross_warehouse_transfer` | 写 | **是** | HIGH | ✅ | ✅ |
| `eam_query_workorder_status` | 只读 | 否 | LOW | — | ✅ 新增 |
| `scada_search_events` | 只读 | 否 | LOW | — | ✅ 新增 |

**审批红线**：`readOnly=false` 的工具一律 `requiresApproval=true`，未审批调用被
`ToolRouter.call()` 阻断并产生 `UNAPPROVED_WRITE_BLOCKED` 告警；已在
`coding/wo3_wo_run.py` 与 `test/data/wo3_workorder_result.json` 中实测验证。

## 三、版本线与迁移

```bash
# 重新生成 v1.1 契约（幂等，输出 changelog 摘要）
python design/contracts/tools/migrations/migrate_tools.py

# 回滚：删除 v1.1 即可，v1.0 原件从不被修改
# 版本记录见 migrations/VERSIONS.md
```

契约版本与评测版本关联：`coding/p0_mcp_tool_selection_eval.py` 分别加载 v1.0 与 v1.1，
量化"硬编码工具表"与"MCP 动态发现"在**新增工具场景**下的选择准确率差异。

## 四、复现评测

```bash
python coding/p0_mcp_tool_selection_eval.py
# 结果：test/data/p0_mcp_tool_selection_result.json
# 报告：design/工单03-4-MCP工具选择准确率对比报告.md
```

## 五、诚实边界

- 本机**无真实 MCP Server / ERP / EAM / SCADA 生产实例**，所有契约为源码级核对 +
  可复现本地代理（`MCP_DYNAMIC_DISCOVERY_PROXY` / `MOCK_*`），不冒充真实系统联调；
- Scada-LTS 在线探查受网络与端口限制，结果为 `4 PASS / 2 可达不可验 / 0 FAIL`，
  详见 `test/scada_probe_live_result.json`；
- `keywords` 字段为本地词法代理评测所需的可解释关键词，非真实 LLM embedding 输出；
  接入真实 MCP Server 后应由服务端 `tools/list` 返回描述，本目录保留为契约基线。
