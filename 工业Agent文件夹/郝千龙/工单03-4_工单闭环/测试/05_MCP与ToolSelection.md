# 工单03-4 MCP Server 与 Tool Selection 测试报告

> 执行时间：2026-11-27　环境：Windows 11 / Python 3.12 / 离线（无外网）
> 代码：`研发/mcp/`（registry / toolbox / server / selector）
> 证据：`05_MCP工具选择.png`、`docs/tool_selection.md`、全量单测 63/63

---

## 1. 自检（真实输出）

```bash
$ python -m src.mcp.server --selftest
{"server": {"name": "industrial-fault-agent", "version": "1.0.0"},
 "tools": ["eam_query_technicians", "erp_query_spare_inventory", "knowledge_stats",
           "scada_get_points", "workorder_create", "workorder_get"],
 "inventory_ok": true}
```

## 2. PyUnit 覆盖（新增 11 项）

| 分组 | 用例 | 结果 |
|---|---|---|
| 注册表 | 工具动态发现 ≥3、Schema 完整 | ✅ |
| 注册表 | 库存查询返回 MOCK 标记 | ✅ |
| 注册表 | 未知工具/缺参抛错 | ✅ |
| 协议 | initialize、tools/list、tools/call | ✅ |
| 协议 | -32601 方法不存在、-32700 解析错误 | ✅ |
| 协议 | 通知无响应 | ✅ |
| 选择器 | 14 条用例 Top-1 全对 | ✅ |
| 选择器 | 库外问题返回澄清 | ✅ |

## 3. Tool Selection 评测（14 条）

- Top-1 准确率：**100%**
- 应澄清样本准确率：**100%**
- 覆盖 6 个工具；含备件号、工单号、测点名三类槽位

| 查询 | 期望 | 实际 |
|---|---|---|
| IGBT 模块 SP-INV-IGBT-03 本地还有库存吗 | erp_query_spare_inventory | 一致 |
| WO-20261127-A1B2C3 这个工单现在什么状态 | workorder_get | 一致 |
| 按这份诊断结果帮我建单派工 | workorder_create | 一致 |
| 读一下 DP_INVERTER_01_TEMP 当前的温度和报警 | scada_get_points | 一致 |
| 今天码头食堂吃什么 | （澄清） | 一致 |

## 4. 安全与幂等

| 场景 | 结果 |
|---|---|
| 低权限 + approved_by | 返回 `ok=false`，拒绝审批派工 |
| 重复建单 | 仓库层幂等，返回同一 workorder_id |
| ERP 异常 | `stock_status=UNKNOWN`，阻断自动派工 |
| 工具内部异常 | JSON-RPC `isError=true`，服务端不崩溃 |

## 5. 未完成项

* 未接真实 ERP/EAM/SCADA，全部 MOCK，响应已标记 `data_status`。
* 当前为 stdio 传输；HTTP/SSE 适配未实现（生产可加，不影响工具契约）。
* 未在 Claude Desktop 实机联调，使用自研客户端与单测覆盖协议。
