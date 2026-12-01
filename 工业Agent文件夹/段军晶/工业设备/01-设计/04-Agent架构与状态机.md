# 04 Agent 架构与状态机

![Agent 诊断状态机](图/04-Agent诊断状态机.svg)

## 1. 强类型 AgentState

实现位置：`app/agent/diagnosis_agent.py` 的 `AgentState`。

| 字段 | 类型 | 说明 |
|---|---|---|
| `session_id` | str | 会话标识，同时作为 Checkpoint 文件名 |
| `query` / `normalized_query` | str | 原始问法与改写后问法 |
| `device_id` / `site_id` | str | 设备与基地 |
| `rewrite` | dict | 黑话命中规则、实体、注入过滤结果 |
| `retrieval` | dict | Top-K 证据、分数拆解、图谱增强、缓存命中 |
| `graph` | dict | 故障码、根因、措施、备件、安全制度、路径 |
| `scada` | dict | 测点、告警、data_status、异常 |
| `fusion` | dict | 确认事实 / 候选原因 / 待验证 / 冲突 |
| `diagnosis` | dict | 六要素结构化结果 |
| `confidence` / `confidence_breakdown` | float / dict | 置信度与可解释拆解 |
| `safety` | dict | LOTO 校验、危险动作、是否重构 |
| `review_status` | str | `NOT_REQUIRED` / `PENDING_REVIEW` |
| `current_node` / `steps` / `tool_calls` | — | 当前节点与步数/工具计数 |
| `trace_id` | str | 全链路追踪 ID |
| `memory_hits` | list | 长期记忆命中（source_type=MEMORY） |
| `status` / `error` | str | RUNNING / OK / FAILED / NEED_REVIEW |

## 2. 十个执行节点

| # | 节点 | 输入 | 输出 | 异常治理 |
|---|---|---|---|---|
| 1 | 输入与安全检查 | Query、设备号 | 过滤后的 Query、活跃告警 | 注入片段剥离，命中即告警 |
| 2 | 工业黑话改写 | Query | 标准术语 + 保留短码 | 规则缓存；保留设备与代码实体 |
| 3 | 混合检索 | 改写 Query | Top-K 证据、分数、p50/p95 | 精排 3s 超时、重试 ≤2，失败降级 RRF |
| 4 | 图谱增强 | 故障码/关键词 | 根因、措施、备件、制度、路径 | 无命中则跳过，不阻断主链路 |
| 5 | SCADA 校验 | 7 个 XID | 数值、时间戳、质量位、状态 | 5s 超时 → 重试 2 次 → 标记不可用/降级 |
| 6 | 多源证据融合 | 检索 + 图谱 + SCADA | 确认事实/候选原因/待验证 | 冲突不掩盖，列入待验证 |
| 7 | 根因推理 | 融合结果 | 故障分类与候选根因 | 历史案例仅作候选，不直接等同当前故障 |
| 8 | 安全红线门禁 | 维修步骤 | 合规步骤或重构步骤 | 缺失 LOTO 强制重构并告警 |
| 9 | 置信度评估 | 六项信号 | 0.5~0.95 校准分 | 无图谱且无异常时上限 0.74 |
| 10 | 人工审核/输出 | 置信度 | 六要素 JSON + Trace | <0.75 进入 PENDING_REVIEW |

## 3. 置信度公式（可解释）

```
raw = 0.28×检索相关性 + 0.24×图谱命中 + 0.18×SCADA质量
    + 0.14×参数一致性 + 0.10×证据完整性 + 0.06×安全合规
calibrated = min(0.95, 0.48 + 0.5×raw)
若既无图谱结果也无参数异常：calibrated = min(calibrated, 0.74)
```

- `SCADA质量`：REAL=1.0，MOCK=0.7，不可用=0.3。
- `参数一致性`：发现越限异常=1.0，否则 0.4。
- 设计意图：**模型自报分数不等于真实概率**，用校准上限与门禁阈值约束。

ERR04 实测：检索 0.61、图谱 1.0、SCADA 0.7、参数一致 1.0、完整性 1.0、安全 1.0 → 0.93。

## 4. 安全红线门禁

实现位置：`app/agent/safety.py`。

- LOTO 五步：停电 → 验电 → 放电 → 挂接地线 → 挂牌上锁（少一步即重构）。
- 高压场景：母线电容放电 ≥15 分钟，母线电压 <36V 方可触碰。
- 危险动作扫描：带电拆盖、短接电容、跳过验电、无票作业等。
- 输出校验：每条维修步骤与安全规则库比对；缺失 LOTO 关键步骤直接拦截重生成。
- 审批：高风险写操作需主管审批；低置信度不得自动派工。

## 5. 多 Agent 协作（Supervisor + Handoff）

实现位置：`DiagnosisAgent` 之后的 `SupervisorAgent`。

```mermaid
sequenceDiagram
  participant U as 技师
  participant S as Supervisor
  participant D as 诊断Agent
  participant P as 备件Agent
  participant E as 派工Agent
  U->>S: ERR04 故障描述
  S->>D: Handoff#1 诊断上下文
  D-->>S: 六要素诊断 JSON + 证据链
  S->>P: Handoff#2 备件核验（同基地/跨仓）
  P-->>S: 库存结果 + 调拨草稿 + 阻断标记
  S->>E: Handoff#3 技师匹配与派工建议
  E-->>S: 推荐名单 + 匹配原因
  S-->>U: 整合结果（冲突时记录仲裁依据）
```

- 结构化交接：每次 Handoff 传递诊断 JSON、证据链与当前 State，禁止裸转交。
- 终止条件：最大 Handoff 8 次；ERR04 演示完成 2 次交接。
- 单体/多 Agent 双版本保留，共用 120 条黄金集评测。

## 6. 三层记忆

| 记忆类型 | 存储 | 键 | 用途 |
|---|---|---|---|
| 短期记忆 | AgentState + Checkpoint JSON | `session_id` | 当前会话上下文、中断恢复 |
| 情景记忆 | `data/runtime/agent_sessions/*.json` | `device_id + session_id` | 同设备本次排查过程 |
| 长期记忆 | `agent_memory.jsonl` + 向量检索 | `entity_id`（设备/部件/故障码） | 跨会话设备画像与历史故障 |

记忆命中以 `source_type=MEMORY` 标识，与 `KNOWLEDGE` 证据区分，避免把历史记忆当成当前证据。

## 7. 中断恢复演示

```bash
# 第一次运行并落 Checkpoint
curl -X POST http://127.0.0.1:8010/api/diagnosis \
  -H "Content-Type: application/json" \
  -d '{"query":"主起升变频器报04","device_id":"EQ-PORT-CRANE-03"}'

# 会话恢复
curl http://127.0.0.1:8010/api/diagnosis/SES-xxxx/checkpoint
```

Checkpoint 文件位于 `02-研发/data/runtime/agent_sessions/`，包含完整 State 与当前节点。

## 8. 失败与降级策略

| 故障 | 策略 | 结果 |
|---|---|---|
| 精排超时 | 重试 2 次后降级 RRF | `reranker_status=fallback`，结果仍可用 |
| SCADA 超时 | 重试 2 次 → 标记 `UNKNOWN` | 降低证据等级与置信度，不编造数值 |
| ERP 异常 | 返回库存未知 | 阻断自动派工，不假定库存充足 |
| EAM 无资质 | 硬过滤 | 返回“无可用持证技师，需人工指派” |
| 知识沉淀回归失败 | 删切片 + 重建 BM25 + 回退案例 | 工单进入异常队列，不静默丢弃 |
| 超步数/超工具数 | 强制终止 | 转人工审核并记录原因 |
