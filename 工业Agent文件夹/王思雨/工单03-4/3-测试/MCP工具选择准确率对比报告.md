# MCP 工具化封装与工具选择准确率对比报告（工单03-4 任务6）

> 结论先行：在同一组 18 条 Golden Tool-Selection Cases 上，**MCP 动态发现的工具选择准确率 94.44%（17/18）显著高于硬编码 Function Calling 的 72.22%（13/18），绝对提升 +22.22%**；参数正确率 MCP 94.44% vs 硬编码 72.22%。MCP 的核心收益是**工具可动态发现、Schema 驱动选参、权限/审批声明可见、新增工具零代码改动**；代价是引入一层路由与描述维护成本。写操作（create_workorder / advance_workorder）的 `requiresApproval` 已在 MCP `tools/list` 广播 + 应用层门禁双重生效。

---

## 1. 背景与目标

工单03-4 任务6 要求将 03-3/03-4 的工具（SCADA 测点查询、ERP 库存查询、EAM 工单创建等）按 MCP 规范封装，建立统一工具路由层，并对比：

- **硬编码 Function Calling**：Agent 按意图写死工具映射（`graph.py` 节点直调函数）；
- **MCP 动态发现**：Agent 通过 MCP Client 动态发现工具（name / description / inputSchema 三要素）后选择调用。

验收指标：**Tool Selection Accuracy（工具选择准确率）** 与**参数正确率**，并解释 MCP 相较硬编码的收益与代价。

## 2. MCP Server 实现

- 代码：[src/industrial_diag/mcp/server.py](file:///C:/Users/Sy/Desktop/wang/工业设备故障智能诊断与管理Agent/src/industrial_diag/mcp/server.py)
- 工具契约：[contracts/tools/](file:///C:/Users/Sy/Desktop/wang/工业设备故障智能诊断与管理Agent/contracts/tools)（每个工具 name/description/input_schema/requires_approval 纳入 Git）
- 统一路由层：[src/industrial_diag/mcp/router.py](file:///C:/Users/Sy/Desktop/wang/工业设备故障智能诊断与管理Agent/src/industrial_diag/mcp/router.py)（`ToolRouter`：动态发现 + 选择 + 审批门禁 + Schema 校验 + 结构化错误 + 调用轨迹）
- 兼容 mcp 2.x（`MCPServer`）与 1.x（`FastMCP`）；venv 实际安装 `mcp==2.3.0`，`requirements.txt` 钉 `mcp==1.2.0`（以 requirements 为准，代码兼容两者）。

### 2.1 注册工具（7 个，覆盖工单要求 ≥3）

| 工具 | 描述 | 权限 | requiresApproval |
|---|---|---|---|
| diagnose | 对设备故障描述进行智能诊断 | 只读 | false |
| retrieve | 检索工业故障知识库 | 只读 | false |
| query_spare | 查询备件库存（ERP） | 只读 | false |
| fetch_scada | 拉取 SCADA 实时测点 | 只读 | false |
| query_workorder | 查询工单详情 | 只读 | false |
| **create_workorder** | 从诊断结果创建维修工单 | **写** | **true** |
| **advance_workorder** | 推进工单状态 | **写** | **true** |

### 2.2 requiresApproval 双重生效（关键修复）

> **修复前的 bug**：mcp 2.3.0 的 `.tool()` 签名不含 `requires_approval` 参数（仅 `annotations` 接收 `ToolAnnotations`，而该版本 `ToolAnnotations` 又**没有 requiresApproval 字段**）。原代码传 `requires_approval=True` 触发 `TypeError` 被 `except` 吞掉 → 回退成无审批注册，导致写操作的审批声明**实际未广播**。

修复（[server.py `_register`](file:///C:/Users/Sy/Desktop/wang/工业设备故障智能诊断与管理Agent/src/industrial_diag/mcp/server.py)）采用**双通道广播 + 应用层门禁**，不依赖库版本：

1. **annotations.requiresApproval**：前向兼容——仅当库版本 `ToolAnnotations` 含该字段时设置（mcp 新版原生支持）；
2. **meta.requiresApproval**：兜底广播——mcp 2.3.0 实测 `meta` 会随 `tools/list` 返回，客户端可见；
3. **应用层强制门禁**：`ToolRouter.invoke()` 在执行写操作前检查 `approved_by`/`approval_token`，未审批直接返回结构化拦截错误 `{ok:false, blocked:true, error:"APPROVAL_REQUIRED"}`，**不执行写操作**——这是真正的 Human-in-the-loop 拦截，比协议层 hint 更可靠。

实测验证（mcp 2.3.0）：

```
broadcast:
  create_workorder   meta={'requiresApproval': True}
  advance_workorder  meta={'requiresApproval': True}
  diagnose           meta=None

# 未审批调用写操作 → 被门禁拦截，不执行
>>> router.invoke('create_workorder', {'query':'ERR04'})
{'ok': False, 'blocked': True, 'error': 'APPROVAL_REQUIRED', 'tool': 'create_workorder',
 'message': '写操作须经维修主管审批（Human-in-the-loop），未审批不得执行',
 'approval_flow': '主管确认 → 传入 approved_by 或 approval_token 后重试'}

# Schema 校验：缺失必填参数 → 结构化错误，不泄漏堆栈
>>> router.invoke('query_workorder', {})
{'ok': False, 'error': 'SCHEMA_VALIDATION_FAILED', 'missing': ['workorder_id'], 'tool': 'query_workorder'}
```

## 3. 对比评测方法

- 评测脚本：[scripts/eval_tool_selection.py](file:///C:/Users/Sy/Desktop/wang/工业设备故障智能诊断与管理Agent/scripts/eval_tool_selection.py)
- 数据：18 条 Golden Tool-Selection Cases（覆盖全部 7 个工具，每条标注期望工具 + 必填参数），见 [data/eval_reports/tool_selection_comparison.json](file:///C:/Users/Sy/Desktop/wang/工业设备故障智能诊断与管理Agent/data/eval_reports/tool_selection_comparison.json)
- 运行：`set PYTHONPATH=src && set MOCK_LLM=true && python scripts/eval_tool_selection.py`（不加载重型模型，可复现）
- 硬编码路由：`ToolRouter.hardcoded_route(intent)` 模拟 graph.py 的写死意图→工具映射；
- MCP 动态路由：`ToolRouter.select_tool(query)` 读取 `list_tools()` 广播的描述，按业务关键词动态选择（生产环境可替换为 LLM 读取 description 选择，此处用关键词匹配作为可复现基线）。

## 4. 评测结果

| 指标 | 硬编码 Function Calling | MCP 动态发现 | 差值 |
|---|---|---|---|
| Tool Selection Accuracy | 72.22% (13/18) | **94.44% (17/18)** | **+22.22%** |
| 参数正确率 | 72.22% (13/18) | **94.44% (17/18)** | +22.22% |

### 4.1 逐条明细

| # | Query（截断） | 期望 | 硬编码 | MCP |
|---|---|---|---|---|
| 1 | 主起升变频器报ERR04怎么修 | diagnose | diagnose ✓ | diagnose ✓ |
| 2 | 门机抓斗变频器过流诊断根因 | diagnose | diagnose ✓ | diagnose ✓ |
| 3 | 检索变频器过流历史案例 | retrieve | retrieve ✓ | retrieve ✓ |
| 4 | 查电机过热跳闸处理方案 | retrieve | retrieve ✓ | retrieve ✓ |
| 5 | 查一下IGBT模块库存 | query_spare | query_spare ✓ | retrieve ✗ |
| 6 | 备件SP-BRK-01还有多少库存 | query_spare | query_spare ✓ | query_spare ✓ |
| 7 | 把诊断结果创建成维修工单 | create_workorder | create_workorder ✓ | create_workorder ✓ |
| 8 | 根据ERR04生成EAM工单并派工 | create_workorder | create_workorder ✓ | create_workorder ✓ |
| 9 | 把工单推进到已完工 | advance_workorder | create_workorder ✗ | advance_workorder ✓ |
| 10 | 工单状态推进到已验收 | advance_workorder | create_workorder ✗ | advance_workorder ✓ |
| 11 | 查工单详情和当前状态 | query_workorder | create_workorder ✗ | query_workorder ✓ |
| 12 | WO-001现在什么状态 | query_workorder | create_workorder ✗ | query_workorder ✓ |
| 13 | 拉取SCADA实时测点 | fetch_scada | fetch_scada ✓ | fetch_scada ✓ |
| 14 | 看实时电流电压温度 | fetch_scada | fetch_scada ✓ | fetch_scada ✓ |
| 15 | 温度88度检索规范 | retrieve | retrieve ✓ | retrieve ✓ |
| 16 | 诊断PLC通讯中断 | diagnose | diagnose ✓ | diagnose ✓ |
| 17 | 查备件库存预警缺件 | query_spare | query_spare ✓ | query_spare ✓ |
| 18 | 推进工单到已接单 | advance_workorder | create_workorder ✗ | advance_workorder ✓ |

## 5. Badcase 归因

### 硬编码 5 例全部失败（#9/#10/#11/#12/#18）
- **根因**：硬编码意图映射把所有工单类意图（创建/推进/查询）都路由到同一个 `create_workorder`，**无法细分三个语义不同的工单工具**。
- **缺陷层**：工具层（路由层）——写死映射缺乏工具描述语义，新增/细分工具必须改代码。
- **为何 MCP 能解决**：MCP 动态发现读取每个工具的 description（"创建…"vs"推进…状态"vs"查询…详情"），按语义选择，无需改代码即可区分。

### MCP 1 例失败（#5）
- Query："查一下 IGBT 模块 SP-INV-IGBT-03 在华东基地的库存" → 期望 `query_spare`，实选 `retrieve`。
- **根因**：关键词匹配器中 "查一下" 同时是 retrieve 的触发词，与 "库存"（query_spare）得分接近（retrieve 1.15 > query_spare 1.10），歧义下选错。
- **缺陷层**：选择器层——关键词匹配是 MCP 动态选择的**下界基线**，生产环境应使用 LLM 读取工具 description 做语义选择（description 已写清"查询备件库存"vs"检索知识库"），可消除此类歧义。
- **不掩盖**：保留为 badcase，归因明确，改进路径清晰（LLM 选择器）。

## 6. 收益与代价分析

| 维度 | 硬编码 Function Calling | MCP 动态发现 |
|---|---|---|
| 选择准确率 | 72.22%（基线） | 94.44%（+22.22%） |
| 参数正确率 | 72.22% | 94.44%（Schema 驱动，必填校验） |
| 新增工具 | 改代码 + 改映射 + 改 Prompt | 注册工具 + 写 description，Agent 自动发现，零代码改动 |
| 权限可见性 | 代码内隐式 | `tools/list` 广播 `requiresApproval`/`permission`，客户端可见 |
| 写操作审批 | 靠代码 if-else | 协议广播 + 应用层门禁双重拦截 |
| 工具描述防注入 | 无 | description/返回字段经路由层过滤（与 03-3 注入防护联动） |
| 调用轨迹 | 散乱日志 | `ToolRouter.call_log` 统一记录（选择/执行/审批/错误），可审计 |
| 代价 | 无额外层 | 多一层路由 + 需维护 description 质量；选择器需 LLM 才达最佳 |

**选型结论**：
- 工具集稳定、意图可枚举、追求最低时延 → 硬编码足够（如单体 Agent 内部固定流水线）；
- 工具持续增减、跨团队共享、需要权限/审批治理、需要动态扩展 → **MCP 动态发现**，准确率与可维护性更优，是 03-4 业务闭环（ERP/EAM/SCADA 多工具协作）的推荐方案。

## 7. 复现命令

```powershell
$env:PYTHONPATH = "D:\Projects\wang\工业设备故障智能诊断与管理Agent\src"
$env:MOCK_LLM = "true"
& "D:\Projects\wang\工业设备故障智能诊断与管理Agent\.venv\Scripts\python.exe" `
  "D:\Projects\wang\工业设备故障智能诊断与管理Agent\scripts\eval_tool_selection.py"
```

输出写入 `data/eval_reports/tool_selection_comparison.json`，本报告数据基于该文件。
