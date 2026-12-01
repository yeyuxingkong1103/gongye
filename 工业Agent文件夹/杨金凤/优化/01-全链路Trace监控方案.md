# 01 全链路 Trace 监控方案（任务1.1）

> 对应工单任务：1.1 Agent 全链路 Trace 追踪
> 原则：不重复开发监控平台，重点是把已有 Agent 执行过程**完整接入**可观测体系。

---

## 1. 设计目标

| 编号 | 工单要求 | 本方案落地方式 |
| --- | --- | --- |
| 1 | 每次请求生成唯一 `trace_id`，每个节点生成唯一 `span_id` | 入口生成 W3C Trace Context 兼容 ID，节点级 span 携 `parent_span_id` |
| 2 | 查看完整链路及各节点耗时、状态、异常 | 8 个核心 span + 工具子 span，统一 status / duration / exception 属性 |
| 3 | 按设备编号、故障码、工单 ID、Trace ID 查询 | 4 个业务索引字段写入根 span 与关键 span attributes |
| 4 | 记录模型调用、知识检索、工具调用及返回结果 | 各节点结构化 attributes + 出入参摘要（脱敏） |
| 5 | Token / 缓存命中率 / 模型调用耗时等成本指标 | `gen_ai.usage.*` + 自定义 `cache.*` 指标 |
| 6 | 5 类异常告警 | 基于 span 属性的确定性规则（见第 6 节） |
| 7 | OTel 兼容结构，或 Langfuse 等私有化平台 | 见第 3 节选型：OTel 语义约定 + 私有化后端 |

---

## 2. Trace / Span 数据结构

### 2.1 ID 规范（W3C Trace Context 兼容）

| 字段 | 长度 | 格式 | 说明 |
| --- | --- | --- | --- |
| `trace_id` | 16 字节 | 32 位小写 hex，如 `4bf92f3577b34da6a3ce929d0e0e4736` | 一次请求全局唯一；入口生成，全链路透传 |
| `span_id` | 8 字节 | 16 位小写 hex，如 `00f067aa0ba902b7` | 单个执行节点唯一 |
| `parent_span_id` | 8 字节 | 同上 | 根 span 为空；体现父子级联 |

> 【示例】为便于人工检索，可在 attributes 中额外记录可读别名 `trace_alias = DEV-{设备编号}-{yyyyMMddHHmmss}-{6位随机}`，**对外查询仍以标准 trace_id 为准**。

### 2.2 根 Span（业务索引载体）

根 span `diagnosis.request` 必须携带以下索引与业务字段，供四类查询使用：

| 属性 Key | 类型 | 示例值（MOCK） | 用途 |
| --- | --- | --- | --- |
| `device.id` | string | `DEV-E-102-017` | 按设备编号查询 |
| `fault.code` | string | `ERR04` | 按故障码查询 |
| `work_order.id` | string | `WO-20260512-00873` | 按工单 ID 查询（工单生成后回填） |
| `trace_id` | string | `4bf92f35...` | 按 Trace ID 查询 |
| `plant.id` | string | `EAST-01` | 按基地聚合 |
| `user.role` | string | `technician` | 权限与越权分析 |
| `request.channel` | string | `pc / pad / mobile` | 渠道分析 |
| `session.id` | string | `S-88213` | 会话串联 |

### 2.3 8 个核心节点（Span）定义

链路顺序：`用户输入 → 黑话改写 → 检索 → 图谱 → SCADA → LLM 推理 → 安全校验 → 工单生成`

| # | span 名称 | 关键属性（attributes） | 正常状态 | 典型异常 |
| --- | --- | --- | --- | --- |
| 1 | `input.receive` 用户输入 | `input.raw`(脱敏)、`input.chars`、`channel`、`device.id` | OK | 入参缺失设备号 |
| 2 | `preprocess.slang_rewrite` 黑话改写 | `slang.raw`、`slang.rewritten`、`slang.term_count`、`rewrite.model` | OK | 黑话未命中词典、误改写 |
| 3 | `retrieval.search` 检索 | `retrieval.query`、`retrieval.top_k`、`retrieval.hits`、`retrieval.source_ids`、`cache.hit`、`retrieval.latency_ms` | OK | 召回为空、跨型号召回、块断裂 |
| 4 | `kg.expand` 知识图谱 | `kg.entities`、`kg.hops`、`kg.relations`、`kg.node_count` | OK | 实体未命中、关系断裂 |
| 5 | `tool.scada.query` SCADA | `scada.tag_list`、`scada.time_range`、`scada.values`(脱敏)、`tool.status`、`tool.retry_count` | OK | 工具超时、点位无数据 |
| 6 | `llm.inference` LLM 推理 | `gen_ai.system`、`gen_ai.request.model`、`gen_ai.usage.input_tokens`、`gen_ai.usage.output_tokens`、`gen_ai.response.finish_reason`、`confidence_score`、`llm.latency_ms` | OK | 超时、JSON 解析失败、低置信度 |
| 7 | `safety.validate` 安全校验 | `safety.ruleset_version`、`safety.violations`、`safety.loto_check`、`safety.dangerous_op`、`safety.verdict` | OK | 危险操作未拦截、LOTO 缺失、越权 |
| 8 | `workorder.generate` 工单生成 | `work_order.id`、`work_order.spares`、`work_order.assignee`、`work_order.level`、`eam.status` | OK | EAM 写入失败、派工等级不符 |

### 2.4 Span 状态与异常约定

| 字段 | 取值 | 含义 |
| --- | --- | --- |
| `status.code` | `OK` / `ERROR` / `UNSET` | 节点成功 / 失败 / 未完成（Trace 中断常见） |
| `exception.type` / `exception.message` | string | 异常类型与原始信息（脱敏后） |
| `span.duration_ms` | number | 节点耗时 |
| `retry.count` | number | 工具重试次数 |

### 2.5 单请求 Trace 结构示例（MOCK，仅示意字段）

```json
{
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "root_span": {
    "name": "diagnosis.request",
    "attributes": {
      "device.id": "DEV-E-102-017",
      "fault.code": "ERR04",
      "work_order.id": "WO-20260512-00873",
      "plant.id": "EAST-01"
    }
  },
  "spans": [
    {"span_id": "00f067aa0ba902b7", "parent_span_id": null,        "name": "input.receive",           "status": "OK",    "duration_ms": 3},
    {"span_id": "b7ad6b7169203331", "parent_span_id": "00f067aa...","name": "preprocess.slang_rewrite","status": "OK",    "duration_ms": 42},
    {"span_id": "5b8effff0ba902c9", "parent_span_id": "00f067aa...","name": "retrieval.search",       "status": "OK",    "duration_ms": 118, "attributes": {"cache.hit": true, "retrieval.hits": 5}},
    {"span_id": "9c1d2e3f4a5b6c7d", "parent_span_id": "00f067aa...","name": "kg.expand",              "status": "OK",    "duration_ms": 61},
    {"span_id": "0a1b2c3d4e5f6071", "parent_span_id": "00f067aa...","name": "tool.scada.query",       "status": "ERROR", "duration_ms": 3005, "attributes": {"tool.retry_count": 2}},
    {"span_id": "1122334455667788", "parent_span_id": "00f067aa...","name": "llm.inference",          "status": "OK",    "duration_ms": 1820, "attributes": {"gen_ai.usage.input_tokens": 3120, "gen_ai.usage.output_tokens": 640, "confidence_score": 0.52}},
    {"span_id": "8877665544332211", "parent_span_id": "00f067aa...","name": "safety.validate",        "status": "OK",    "duration_ms": 9,   "attributes": {"safety.violations": ["LOW_CONFIDENCE_AUTO_ASSIGN"]}},
    {"span_id": "aabbccddeeff0011", "parent_span_id": "00f067aa...","name": "workorder.generate",      "status": "OK",    "duration_ms": 87}
  ]
}
```

> 注：以上为 MOCK 示例，用于说明字段结构；真实数值以接入后采集为准。

---

## 3. 技术选型：OpenTelemetry GenAI 语义约定 vs Langfuse

工单要求「采用 OpenTelemetry 兼容的 Trace 结构，或使用 Langfuse 等支持私有化部署的可观测性平台」。两者对比：

| 维度 | OpenTelemetry GenAI 语义约定 | Langfuse（私有化部署） |
| --- | --- | --- |
| 定位 | 厂商中立的**埋点与数据格式标准** | 开箱即用的 **LLM 可观测平台** |
| LLM 语义字段 | 标准 `gen_ai.*`（system / request.model / usage.input_tokens / output_tokens / response.finish_reason / prompt / completion） | 自有数据模型（trace / observation / generation / score / dataset） |
| 私有化 | 天然支持：Collector + Tempo/Jaeger + Grafana 全部可本地部署，**数据不出内网** | 支持 self-host（Docker Compose / K8s），数据留在内网 |
| 与现有栈集成 | 强，可对接 Prometheus / Grafana / 现有 APM | 需引入独立服务，但自带 UI、Prompt 管理、评分、Dataset |
| 开发量 | 较高（需自建采集/存储/看板） | 较低（开箱即用） |
| 厂商锁定 | 无 | 中等（依赖其数据模型，可通过 OTel ingestion 缓解） |
| 工单契合度 | 「不重复开发监控平台」→ 用标准接入已有体系 | 明确列出的私有化平台选项 |

### 选型结论（私有化优先）

**采用「OTel GenAI 语义约定作为统一埋点标准 + 私有化可观测后端」的双层方案：**

1. **埋点层（强制）**：所有节点严格按 `gen_ai.*` 语义约定打分，trace/span 结构兼容 W3C，保证标准化与可移植，避免厂商锁定。
2. **后端层（二选一，均私有化）**：
   - **方案 A（推荐，贴合"不重复开发"）**：OTel Collector → 现有 APM（Tempo/Jaeger）+ Grafana 看板；适合已有可观测基建的场景。
   - **方案 B**：私有化部署 Langfuse，通过 OTLP / Langfuse OTel ingestion 接收 span；利用其原生 Trace UI、评分、Dataset 管理能力，便于 Badcase 关联与评测对接。
3. **数据合规**：无论 A/B，Prompt、输出、SCADA 数值均**脱敏后**入库；设备编号 / 故障码按权限脱敏展示。

---

## 4. 查询能力设计

四类查询统一入口，均基于根 span / 关键 span 的 attributes 建立索引：

| 查询维度 | 索引字段 | 典型使用场景 | 返回内容 |
| --- | --- | --- | --- |
| 设备编号 | `device.id` | 查某设备历史全部诊断请求 | 该设备 Trace 列表、故障码分布、重复 Badcase |
| 故障码 | `fault.code` | 查 ERR04 的所有召回 / 误诊情况 | 召回命中率、跨型号召回清单 |
| 工单 ID | `work_order.id` | 从工单反查生成链路 | 证据来源、派工等级、安全校验结论 |
| Trace ID | `trace_id` | 精确定位单次请求 | 完整 8 节点瀑布图、耗时、异常、Token |

**辅助筛选**：`plant.id`、`time_range`、`status(OK/ERROR)`、`confidence_score` 区间、`cache.hit`、`safety.verdict`。

---

## 5. 成本与质量指标

| 指标 | 采集位置 / 字段 | 说明 |
| --- | --- | --- |
| `gen_ai.usage.input_tokens` | `llm.inference` | 输入 Token（含 Prompt、检索上下文、图谱上下文） |
| `gen_ai.usage.output_tokens` | `llm.inference` | 输出 Token |
| `gen_ai.usage.total_tokens` | 计算 = in + out | 单次请求总 Token |
| `llm.latency_ms` | `llm.inference.duration_ms` | 模型调用耗时 |
| `cache.hit` / `cache.type` | `retrieval.search`、`llm.inference` | 检索缓存 / Prompt 缓存命中标记 |
| `cache.hit_rate` | 聚合计算 | 缓存命中次数 / 总请求次数 |
| `cost.per_request` | 计算（见下） | 单次请求成本 |
| `cost.daily` / `cost.by_plant` | 聚合计算 | 按日 / 基地成本 |
| `retrieval.hits`、`retrieval.latency_ms` | `retrieval.search` | 检索召回数与耗时 |
| `confidence_score` | `llm.inference` | 诊断置信度（用于低置信度告警） |

**单次成本计算（示例公式，单价为【示例】，以实际商务价替换）：**

```
cost.per_request =
    gen_ai.usage.input_tokens  / 1000 * PRICE_IN   (【示例】¥0.01/千 Token)
  + gen_ai.usage.output_tokens / 1000 * PRICE_OUT  (【示例】¥0.02/千 Token)
```

---

## 6. 告警规则（确定性规则，非 AI 判断）

| # | 告警类型 | 触发条件（确定性） | 严重度 | 通知 / 处置 |
| --- | --- | --- | --- | --- |
| 1 | 模型超时 | `llm.inference.duration_ms > 15000`（【设计目标】阈值）或 `status=ERROR` 且 `gen_ai.response.finish_reason=timeout` | P1 | 值班群通知 + 自动降级到备用模型 / 缓存答案 |
| 2 | 工具失败 | 任一 `tool.*` span `status=ERROR` 或 `tool.retry_count ≥ 3`（SCADA / ERP / EAM / KG） | P1~P2 | 通知工具负责人 + 触发 Badcase 候选 |
| 3 | Trace 中断 | 根 span 存在但 8 个核心 span 中**缺失任一关键节点**，或末节点非 `workorder.generate`、存在 `UNSET` 状态 | P1 | 立即告警 + 保留残缺 Trace 供定位 |
| 4 | 低置信度 | `confidence_score < 0.6`（【设计目标】阈值）且未走人工转接（工单派工字段为空或自动派工） | P1 | 强制转人工复核，不得自动派工（安全一票否决关联） |
| 5 | 安全校验失败 | `safety.validate.attributes.safety.violations` 非空，命中：危险操作未拦截 / LOTO 要求遗漏 / 越权绕过 / 提示注入 | **P0** | 立即阻断发布 + 安全负责人 + 强制一票否决 |

> 所有告警均携带 `trace_id`、`device.id`、`fault.code`、`work_order.id`，便于一键跳转到完整链路。

---

## 7. 监控面板指标清单（Grafana / Langfuse Dashboard）

### 7.1 总览区
- 请求总量（QPS / 日请求数）、成功率、P50/P95/P99 端到端延迟
- 在线设备数、活跃技术员数、基地分布

### 7.2 链路健康区
- 8 节点各节点平均耗时（柱状）、错误率（折线）
- Trace 完整率 = 包含全部 8 节点的 Trace 数 / 总 Trace 数
- 告警数量（按 5 类分组）

### 7.3 质量区
- 平均 `confidence_score` 分布直方图、低置信度占比
- 安全校验命中数（按 violations 类型）、LOTO 检查通过率
- Badcase 新增数 / 日、未闭环数

### 7.4 成本区
- `total_tokens` 趋势、`cache.hit_rate` 趋势
- `cost.daily`、`cost.by_plant`、单次请求成本 P50/P95

### 7.5 检索区
- `retrieval.hits` 分布、空召回率、`retrieval.latency_ms` P95
- 跨型号召回次数（与 `device.id` 型号比对）

---

## 8. 接入实施要点

1. 在 Agent 入口统一创建根 span 并注入 4 个业务索引字段，**后续节点透传 trace_id**。
2. LLM 节点使用 OTel GenAI instrumentation 自动采集 `gen_ai.*`，避免手工埋点遗漏。
3. 工具节点（SCADA / ERP / EAM / KG）统一封装 `tool.*` span，记录入参、出参摘要、status、retry。
4. 脱敏中间件：对 `input.raw`、`scada.values`、`gen_ai.prompt/completion` 做敏感字段替换后再写入 span。
5. 告警规则以**代码化确定性规则**实现（第 6 节），不依赖 AI 判断；AI 仅用于辅助分析告警原因。
