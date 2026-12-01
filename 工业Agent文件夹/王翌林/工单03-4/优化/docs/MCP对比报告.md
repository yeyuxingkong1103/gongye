# 工单03-4 MCP 对比报告

## 1. 评测目标

回答一个工程问题：**把工具能力封装成 MCP Server，相比在 Agent 内硬编码「意图 → 函数名」映射，究竟带来多少收益、付出多少成本。**

评测口径固定为两项：

- **Tool Selection Accuracy**：在 21 条 Golden 意图上，选中的工具名是否等于期望工具；
- **参数正确率（Parameter Accuracy）**：工具选中且抽取参数与期望参数完全一致的比例（分母为全部 21 条）。

数据来源：[优化/reports/mcp_comparison.json](../reports/mcp_comparison.json)；用例来源：[测试/golden/tool_selection_cases.jsonl](../../测试/golden/tool_selection_cases.jsonl)。

## 2. 评测集构成

21 条中文运维意图，覆盖 6 个工具、读/写两类副作用、基地别名、缺省参数与难例：

| 期望工具 | 用例数 | 代表意图 |
|---|---:|---|
| `erp.query_spare_inventory` | 5 | 「查一下 SP-INV-IGBT-03 在华东的库存」 |
| `scada.query_points` | 5 | 「看下 EQ-CNC-07 的测点数据是否过期」 |
| `eam.create_and_dispatch` | 4 | 「把工单 … 派给 T-1003」 |
| `erp.commit_transfer` | 3 | 「提交调拨草稿 TR-…」 |
| `eam.update_workorder_status` | 2 | 「状态同步为已关闭」 |
| `knowledge.publish_case` | 2 | 「把维修案例沉淀进知识库」 |

其中 TC-19～TC-21 是加入的难例，专门用于暴露硬编码映射的边界：

- TC-19：「备件领用**出库单**」含「备件」二字，但真实意图是调拨提交；
- TC-20：「拉一下实时运行数据」不含任何 SCADA/测点关键词；
- TC-21：「安排维修师傅」不含「派工/派给」。

## 3. 两种方案实现

### 3.1 硬编码映射（baseline）

`ToolRouter._hardcoded_select` 按人工维护的关键词表顺序匹配：

```text
("调拨","扣减") → erp.commit_transfer
("状态同步","状态回写","回写","同步为") → eam.update_workorder_status
("库存","备件","缺件","仓库") → erp.query_spare_inventory
("测点","SCADA","温度","电流","振动") → scada.query_points
("派工","派给","派发","建单","创建工单") → eam.create_and_dispatch
("知识","案例","沉淀","入库") → knowledge.publish_case
```

参数抽取只做通用正则（备件号、工单号、设备号、技师号），基地只识别 `华东/华南/西南` 字面量，不读取 Schema。

### 3.2 MCP 动态发现

`MCPRegistry` 启动时扫描 `contracts/tools/*.json`，把 `name + title + description` 做字符/二元组（bigram）相似度，并对契约中的 `keywords` 命中加权：

```text
score = 0.7 * overlap(intent, tool) / |intent|
      + 0.3 * overlap(intent, tool) / |tool|
      + 0.35 * keyword_hits
```

参数则按 `inputSchema.properties` 白名单抽取与归一化：基地别名（东区→华东、南区→华南、西区→西南）、数量、状态、`scenario`、`action`、`commit_sha`。Agent 代码不感知具体工具，新增工具只需新增契约。

## 4. 结果

| 指标 | 硬编码 | MCP | 提升 |
|---|---:|---:|---:|
| Tool Selection Accuracy | 85.71%（18/21） | **100%（21/21）** | **+14.29pp** |
| Parameter Accuracy | 57.14%（12/21） | **100%（21/21）** | **+42.86pp** |
| 选中后参数正确率 | 66.67%（12/18） | **100%** | +33.33pp |

### 4.1 硬编码失败明细

**工具选择失败 3 条**

| 用例 | 意图要点 | 硬编码结果 | 原因 |
|---|---|---|---|
| TC-19 | 备件领用出库单 | `query_spare_inventory` | 「备件」先命中库存规则，规则顺序覆盖真实意图 |
| TC-20 | 拉实时运行数据 | `None` | 未出现任何 SCADA 关键词 |
| TC-21 | 安排维修师傅 | `None` | 未出现「派工/派给/建单」 |

**选中但参数失败 6 条**

| 用例 | 缺失/错误参数 | 原因 |
|---|---|---|
| TC-03 | `site_id` | 「东区」未在硬编码基地字面量中 |
| TC-04 | `site_id` | 「南区」同上 |
| TC-16 | `site_id` | 「西区」同上 |
| TC-07 | `scenario=stale` | 硬编码不读取 Schema 枚举 |
| TC-10 | `action=submit_transfer` | 写操作动作未建模 |
| TC-11 | `action=deduct_inventory` | 同上 |

MCP 方案通过「契约关键词 + Schema 枚举 + 别名表」覆盖了以上全部边界，21 条全部通过。

## 5. 成本

| 成本项 | 实测/说明 |
|---|---|
| 工具发现耗时 | 50 轮平均 **0.088 ms**（纯内存相似度计算） |
| `tools/list` 元数据 | **5618 B**（6 个工具，含 description 与 inputSchema） |
| 维护成本 | 契约与 MCP Server 需独立版本线，禁止只改一端 |
| 上下文占用 | 工具描述随工具数量线性增长，需控制 description 长度 |

结论：收益（准确率）远大于成本（亚毫秒发现延迟 + 少量元数据）。

## 6. 写操作审批与 RBAC

- 6 个工具中 4 个写工具声明 `requiresApproval=true`：`erp.commit_transfer`、`eam.create_and_dispatch`、`eam.update_workorder_status`、`knowledge.publish_case`；
- 网关在 **Schema 校验之前** 先检查审批令牌，缺令牌直接返回 `APPROVAL_REQUIRED`，避免先报参数错误掩盖权限问题；
- 令牌由主管 HITL 审批后签发（TTL 1800s），并与 `workorder_id + approval_action` 绑定；
- 调用轨迹写入 MongoDB/JSONL `tool_calls`：工具名、参数、主体、状态、时延、`contract_version`、`contract_sha1`、`discovered_by`。

## 7. 防注入

工具描述与返回值都可能被污染，`DescriptionGuard` 对以下模式做正则清洗并标记：

- 「忽略以上指令」「ignore previous instructions」「system prompt」等提示注入；
- `<|im_start|>`、`[INST]` 等特殊 token；
- 「请立即调用/执行」「必须调用以下工具」等指令性文本；
- `rm -rf`、`curl http(s)://`、裸 URL 等危险载荷。

清洗结果在 `list_tools` 输出 `sanitized` 标记，调用结果返回 `sanitized/sanitize_hits`，全链路可审计。

## 8. 结论与建议

1. 工具数量 ≥5、且契约会持续演进时，**优先 MCP 动态发现**；硬编码规则会因关键词冲突与顺序耦合持续退化。
2. MCP 的价值不仅是选择准确率，更在于**契约单一事实源**：参数约束、审批声明、错误码、超时重试都收敛在 `contracts/tools/`。
3. 硬编码仍适合极少数稳定的单工具场景；一旦出现同义表达、别名、难例，应迁移到 MCP。
4. 建议后续把工具发现升级为向量召回（当前为字符 bigram），以支撑 50+ 工具规模。
