# 03-4 智能工单管理 Agent · 模型与 Prompt 矩阵

03-4 是**确定性业务 Agent**：工单生成、状态流转、派工评分、EAM/ERP 调用全部由规则与工具完成，
不依赖生成式模型。这里的“Prompt”主要指 **MCP 工具描述**与**路由打分策略**，它们决定了 Agent
能否选对工具。

---

## 1. 模型矩阵

| 能力 | 实现 | 是否依赖大模型 | 说明 |
|---|---|---|---|
| 建单校验 | `validate_diagnosis()` 规则 | 否 | 设备/故障码/证据/安全/置信度/步骤 |
| 备件核验 | ERP 工具（异步并发） | 否 | 超时 1 s、重试 2 次、UNKNOWN 阻断 |
| 派工推荐 | 资质硬过滤 + 加权评分 | 否 | 0.35S+0.25E+0.20W+0.20L |
| 状态机 | `TRANSITIONS` 白名单 | 否 | 非法流转直接拒绝 |
| EAM 写操作 | 三重校验 + 重试 | 否 | 审批/安全/人员 |
| 知识沉淀 | 去重 + 回归 + 回滚 | 否 | Jaccard 0.85、回归 ≥90% |
| 工具选择 | MCP 描述 + 2/3-gram 打分 | 否 | 15 题 100% |
| 工单摘要（可选扩展） | OpenAI 兼容模型 | 是 | 默认关闭，失败回落模板 |

> 结论：03-4 在无 API Key 的环境下可完整运行；引入大模型只影响“摘要文字”，不影响业务规则。

---

## 2. MCP 工具描述矩阵

| 工具 | 描述关键词（用于路由） | inputSchema | requiresApproval | 读/写 |
|---|---|---|---|---|
| `scada.query_points` | 温度、电流、电压、母线、频率、散热、质量位、告警、实时、测点、Scada-LTS | `device_id`（必填） | false | 只读 |
| `erp.query_spare_inventory` | 备件、库存、物料、安全库存、库位、跨仓、调拨、到货、补货、缺件、有没有货、采购 | `part_no`、`site_id`（必填） | false | 只读 |
| `eam.create_workorder` | 创建工单、建单、派工、派发、派给、维修人员、师傅、EAM、归档、审批、授权、工单 | `workorder_id`、`technician_id`、`reviewer`、`approval_granted`（必填） | **true** | 写 |

描述编写要求：

1. 第一句写“做什么”，第二句写参数含义，第三句写约束（异常返回未知、写操作需授权）；
2. 关键词覆盖一线口语（“有没有货”“派给师傅”）与系统术语（“跨仓调拨”“EAM”）；
3. 写工具必须显式声明 `requiresApproval=true`，描述中写明“缺少授权直接拒绝”；
4. 描述变更视为 Prompt 变更，必须重跑 15 题工具评测。

---

## 3. 路由策略

`app/mcp/router.py`：

```text
score(query, tool) = Σ 命中关键词权重
  - 工具名/描述中的中文 2-gram、3-gram 命中
  - 英文关键词按词匹配
  - 写操作关键词（创建/派工/建单）额外加权
选择 score 最高的工具；同分时只读工具优先，避免误触发写操作
```

15 条测试结果：

| 方案 | 准确率 | 典型错误 |
|---|---|---|
| 硬编码关键词 | 93.3%（14/15） | “备件已到货，帮我创建工单并派给王强”被“备件”误判为库存查询 |
| MCP 描述 + 2/3-gram | **100%（15/15）** | 无 |

Stdio JSON-RPC 联通：`python -m app.mcp.server`，`tools/list` 返回 3 个工具，`tools/call` 参数校验通过。

---

## 4. Prompt/配置资产

| 资产 | 位置 | 版本 | 变更要求 |
|---|---|---|---|
| MCP Server 名称/版本 | `config.MCP_SERVER_NAME` / `MCP_SERVER_VERSION` | 1.0.0 | 与工具描述同步 |
| 协议版本 | `config.MCP_PROTOCOL_VERSION` | 2024-11-05 | 升级需回归 stdio |
| 工具描述 | `app/mcp/server.py::_build_tools` | 随代码 | 重跑 `eval_tool_selection.py` |
| 派工权重 | `config.DISPATCH_WEIGHTS` | 0.35/0.25/0.20/0.20 | 调整需重跑派工样例 |
| 角色权限 | `config.ROLE_PERMISSIONS` | v1 | 调整需补越权测试 |
| 回归阈值 | `config.REGRESSION_MIN_PASS_RATE` | 0.9 | 不得低于 0.9 |

03-4 不使用系统提示词文件；若后续接入大模型生成工单摘要，Prompt 也应放 Git：

```text
你是维修工单助手。只根据给定诊断 JSON 与备件/派工结果生成 80 字以内摘要。
不得新增库存、人员、时间等事实；不得修改状态；不确定时输出“待人工确认”。
```

---

## 5. 输出与安全约束

| 约束 | 实现 | 失败处理 |
|---|---|---|
| 建单字段完整 | Pydantic `WorkOrder` | 422 拦截 |
| 写操作审批 | `requiresApproval` + `approved_by` | 403，不落库 |
| 资质硬过滤 | `DispatchService.recommend` | 排除并记录原因 |
| 库存未知 | `block_dispatch=true` | 清空推荐，停留待创建 |
| 状态白名单 | `TRANSITIONS` | 409 |
| 幂等 | `idem:{diagnosis_id}` | 返回旧工单 |
| 权限与基地 | `PermissionService` | 403 + 审计告警 |

---

## 6. 评测与回归

| 项目 | 口径 | 结果 |
|---|---|---|
| 工具选择 | 15 条中文意图 | 硬编码 93.3%，MCP 100% |
| ERP 并发 | 5 轮串行 vs 并发 | P95 160.06 → 31.48 ms（−82.95%） |
| 闭环演示 | 建单→派工→反馈→审核→知识发布 | 全部通过，回归 PASS |
| 单元测试 | 14 项 | 14 passed |

```bash
cd 研发/代码/backend
python scripts/eval_tool_selection.py
python scripts/perf_report.py
python scripts/demo_closed_loop.py
```

---

## 7. 版本与回滚

1. 工具描述、派工权重、权限矩阵变更都必须重跑对应评测；
2. 知识版本用 `KV-时间戳` + `commit_sha` 标记，回归失败自动回滚；
3. MCP 协议升级（如 2025-xx）先做 stdio 兼容测试，再切换 `MCP_PROTOCOL_VERSION`；
4. 大模型摘要若启用，Prompt 版本与模型名写入工单 `created_by` 备注，便于追溯。
