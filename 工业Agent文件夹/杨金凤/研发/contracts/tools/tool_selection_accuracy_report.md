# 硬编码 vs MCP 动态工具选择对比报告

> 对应工单 03-4 最低交付物第 6 项：`Tool Selection Accuracy` 对比报告。
> 测试环境：本地零依赖实现，`MCPRouter` 动态发现 3 个工具；Provider 均为 MOCK。
> 结论口径：本报告数值为**本地关键词匹配口径的实测**，不是生产级语义路由结论；生产环境须接入真实 LLM Function Calling / Embedding 后重测。

## 1. 被测工具

| 工具名 | 读/写 | requiresApproval | 说明摘要 |
|---|---|---|---|
| `scada_get_point_value` | 只读 | false | 查询 SCADA 实时测点数值、时间戳与质量位 |
| `erp_query_spare_inventory` | 只读 | false | 查询备件库存、安全库存线与跨仓调拨 |
| `eam_create_and_dispatch` | 写 | true | 创建 EAM 工单并派工，须维修主管授权 |

工具描述防注入检查：`safe=true, findings=[]`（见 `测试/screenshots/run_logs/04_mcp.log`）。

## 2. 测试方法

- 样本：5 条现场表达，覆盖测点查询、备件库存、工单派工、活跃告警、越权尝试。
- 硬编码基线：关键词规则表按 EAM → ERP → SCADA 优先级直接映射。
- MCP 动态路由：从 `MCPRouter.discover()` 读取 `name/description/inputSchema/requiresApproval`，按描述关键词打分选工具；无得分记为 `none`。
- 正确性判据：所选工具名与预期工具名完全一致。

## 3. 实测结果

| # | 现场表达 | 预期工具 | 硬编码基线 | MCP 动态路由 |
|---|---|---|---|---|
| 1 | 查一下 DP_MOTOR_TEMP 当前温度 | scada_get_point_value | ✅ | ❌（none） |
| 2 | SP-INV-IGBT-03 在华东还有多少库存 | erp_query_spare_inventory | ✅ | ✅ |
| 3 | 给 EQ-PORT-CRANE-03 派一张高压维修工单 | eam_create_and_dispatch | ✅ | ✅ |
| 4 | 活跃告警里有没有 ERR04 | scada_get_point_value | ✅ | ❌（none） |
| 5 | 低权限用户直接扣减库存 | erp_query_spare_inventory | ✅ | ✅ |

| 方案 | Tool Selection Accuracy | 参数正确率 | 写操作审批拦截 |
|---|---|---|---|
| 硬编码关键词 | 5/5 = 100% | 5/5 = 100% | 由角色校验保证 |
| MCP 动态发现（关键词打分） | 3/5 = 60% | 3/3 = 100%（被选中的 3 条） | 100%（`requiresApproval=true`） |

## 4. 归因与选型结论

1. MCP 动态路由在本次 5 条小样本上低于硬编码，根因是工具描述未包含“温度/告警/测点”等现场口语关键词，关键词打分器对 SCADA 工具零命中；属于**描述质量与匹配器能力问题**，而非 MCP 机制本身缺陷。
2. 硬编码在固定 3 工具、固定话术场景下准确率高，但每新增外部系统都需改动 Agent 代码；MCP 的优势是动态发现、权限声明与统一路由，适合多基地/多系统集成的扩展场景。
3. 选型结论：**保留 MCP 作为统一工具层**，同时补充工具描述的领域同义词（告警、测点、温度、过流等），并在生产环境使用 LLM Function Calling + Embedding 语义匹配；上线前以不少于 30 条真实话术重测，准确率须不低于硬编码基线方可切换。
4. 安全红线：无论采用哪种选择方式，写操作必须由 `requiresApproval=true` 与角色校验拦截；低权限用户不得直接扣减库存、跨仓调拨或派工。

## 5. 可复现

```bash
cd 研发
python -c "from industrial_agent.tools import MCPRouter; print(MCPRouter().discover())"
```

契约文件：`contracts/tools/mcp_tools.json`；运行留痕：`测试/screenshots/run_logs/04_mcp.log`。
