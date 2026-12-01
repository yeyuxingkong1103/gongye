# 工单03-4 MCP Server 与 Tool Selection

> 目标：把 ERP / EAM / 工单 / SCADA 能力以 **MCP（Model Context Protocol）** 暴露给外部 Agent，支持工具动态发现与可解释的工具选择。
> 代码：`研发/mcp/registry.py`（注册表）、`toolbox.py`（6 个工具）、`server.py`（stdio JSON-RPC）、`selector.py`（工具路由）。
> 证据：`测试/05_MCP工具选择.png`、`docs/tool_selection.md`。

---

## 一、接入方式

```json
{
  "mcpServers": {
    "industrial-fault-agent": {
      "command": "python",
      "args": ["-m", "src.mcp.server"],
      "env": {"IA_API_KEY": "***"}
    }
  }
}
```

协议：JSON-RPC 2.0 / MCP `2024-11-05`，stdio 一行一条消息。
支持方法：`initialize`、`notifications/initialized`、`ping`、`tools/list`、`tools/call`。

## 二、工具清单（动态发现）

| 工具 | 用途 | 必填参数 | 失败行为 |
|---|---|---|---|
| `erp_query_spare_inventory` | 本地库存、安全库存、库位、跨仓与 ETA | part_no | ERP 异常返回 `UNKNOWN`，不假定有货 |
| `eam_query_technicians` | 在岗技师、证书、负荷 | site_id | 无符合资质返回空列表 |
| `workorder_create` | 由六要素诊断建单（幂等） | diagnosis, device_id, operator | 字段不全返回 missing；未审批不派工 |
| `workorder_get` | 工单详情、状态与审计事件 | workorder_id | 不存在返回 `ok=false` |
| `scada_get_points` | 测点快照（值/时间戳/Quality） | 无 | 超时重试后标记 `UNAVAILABLE` |
| `knowledge_stats` | 图谱节点/边与索引规模 | 无 | 无索引返回 0 |

## 三、协议样例

### 3.1 tools/list

Request：
```json
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
```
Response（截取一个工具）：
```json
{"jsonrpc":"2.0","id":2,"result":{"tools":[{
  "name":"erp_query_spare_inventory",
  "description":"查询 ERP 备件本地库存、安全库存、库位与跨仓库存；异常返回 UNKNOWN。",
  "inputSchema":{"type":"object","properties":{
    "part_no":{"type":"string"},
    "site_id":{"type":"string","description":"基地编码","default":"East_China"}},
    "required":["part_no"]}}]}}
```

### 3.2 tools/call

Request：
```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{
  "name":"erp_query_spare_inventory",
  "arguments":{"part_no":"SP-INV-IGBT-03","site_id":"East_China"}}}
```
Response：
```json
{"jsonrpc":"2.0","id":3,"result":{"isError":false,"content":[{"type":"text",
 "text":"{\"ok\":true,\"data\":{\"part_no\":\"SP-INV-IGBT-03\",\"local_stock\":0,\"is_shortage\":true,\"stock_status\":\"OK\",\"stock_data_status\":\"MOCK\"}}"}]}}
```

### 3.3 错误码

| 场景 | code | 说明 |
|---|---|---|
| JSON 解析失败 | -32700 | Parse error |
| 协议字段缺失 | -32600 | Invalid Request |
| 方法不存在 | -32601 | Method not found |
| 工具不存在/缺参 | -32602 | Invalid params |
| 工具内部异常 | -32603（result.isError=true） | 不崩溃服务端 |

## 四、Tool Selection

规则：关键词 + 槽位（备件号/工单号/测点号）加权，输出 Top-3 候选与理由；低于阈值要求澄清，禁止乱调工具。

评测集 14 条（6 工具 + 2 条应澄清），实测 **Top-1 100%**、澄清准确率 **100%**。
样例：

| 查询 | 选中 | 理由 |
|---|---|---|
| IGBT 模块 SP-INV-IGBT-03 本地还有库存吗 | erp_query_spare_inventory | 命中"备件/库存" + SP- 槽位 |
| WO-20261127-A1B2C3 这个工单现在什么状态 | workorder_get | WO- 工单号槽位 |
| 今天码头食堂吃什么 | （澄清） | 未命中任何工具规则 |

## 五、自检与测试

```bash
python -m src.mcp.server --selftest      # 初始化 + 工具发现 + 一次库存查询
python -m unittest tests.test_mcp -v     # 11 项：协议、工具、选择器
python -m eval.tool_selection            # 生成 docs/tool_selection.md
```

## 六、验收对照

| 要求 | 证据 | 状态 |
|---|---|---|
| MCP Server ≥3 工具 | 6 个工具，`tools/list` 动态返回 | ✅ |
| 动态发现 | 注册表装饰器 + `tools/list` | ✅ |
| Tool Selection 报告 | 14 条 100%，`05_MCP工具选择.png` | ✅ |
| 协议错误处理 | -32700/-32600/-32601/-32602 + isError | ✅ |
| 低权限不能审批派工 | `workorder_create` 角色校验 | ✅ |

> 说明：当前为 stdio 传输，生产可加 HTTP/SSE 适配；工具返回的外部数据默认 Mock，已在字段中标记。
