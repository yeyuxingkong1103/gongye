# HTTP JSON 接口文档（v1）

Base URL：`http://127.0.0.1:8030/api/v1`　｜　OpenAPI：`/docs`

所有响应均为 JSON；写操作必须携带审批人（`approved_by` 或 `supervisor`），
低置信度诊断返回 `manual_review`，不得隐式派工。

## 1. 健康检查

`GET /health`

```json
{"status": "ok", "time": "2026-11-27T19:30:00", "config_version": "ret-v1.0-v1.0-k60-b3.0", "scada_mode": "auto"}
```

## 2. 故障诊断

`POST /diagnose`

请求：

```json
{"query": "主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因", "session_id": "S-001", "role": "technician"}
```

响应（节选）：

```json
{
  "session_id": "S-001",
  "node": "output",
  "steps": 9,
  "tool_calls": 1,
  "human_review": {"required": false, "status": "NOT_REQUIRED"},
  "result": {
    "trace_id": "S-001",
    "data_status": "MOCK",
    "fault_classification": {
      "device_id": "EQ-PORT-CRANE-03",
      "fault_type": "变频器加速运行过电流故障",
      "fault_code": "ERR04",
      "root_cause": "IGBT 模块异常或驱动电路失效；输出电缆相间短路或对地绝缘偏低",
      "root_cause_candidates": [
        {"candidate": "IGBT 模块异常或驱动电路失效", "status": "已确认", "support": "知识图谱"},
        {"candidate": "输出电缆相间短路或对地绝缘偏低", "status": "待检测确认", "support": "知识图谱"}
      ]
    },
    "confidence_score": 0.81,
    "confidence_basis": {"retrieval": 0.95, "graph": 1.0, "scada": 0.65, "evidence_completeness": 1.0, "penalty": 0.1},
    "evidence_sources": [
      {"source": "DOC-9A1B2C3D4E", "section": "案例 21：伺服使能即报过流", "evidence_type": "HISTORICAL_CASE", "data_status": "KNOWLEDGE", "match_rate": 0.91},
      {"source": "Neo4j知识图谱", "section": "故障码 ERR04", "evidence_type": "GRAPH", "data_status": "KNOWLEDGE"},
      {"source": "Scada-LTS", "metric": "DP_INVERTER_01_CURRENT_U", "value": 410.0, "unit": "A", "quality": "GOOD", "data_status": "MOCK", "timestamp": "2026-11-27T19:30:01"}
    ],
    "repair_steps_with_safety": [
      {"step_order": 1, "is_safety_warning": true, "action": "按照电气安全红线执行 LOTO：停电→验电→…→挂牌上锁"},
      {"step_order": 2, "is_safety_warning": false, "action": "读取 ERR04 发生时的输出电流、母线电压、加速时间"}
    ],
    "required_spares": [
      {"part_no": "SP-INV-IGBT-03", "part_name": "IGBT模块", "quantity": 1, "stock_status": "OUT", "is_shortage": true, "spare_alert": "备件缺失预警"}
    ],
    "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1", "assignee_skill_required": "高压电工持证 + 变频器维修经验"},
    "dispatch": {"strategy": "auto", "status": "PENDING_APPROVAL"}
  },
  "trace": {"reranker_status": "rule_reranker", "timing_ms": {"rewrite": 0.3, "recall_parallel": 28.4, "rerank": 1.1, "total": 32.6}}
}
```

## 3. 端到端闭环

`POST /e2e`（同一请求体）→ 诊断 + ERP + 派工 + 工单 + 反馈 + 审核 + 飞轮，返回 `workorder_id`、
`handoffs`、`flywheel`。

## 4. 工单

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/workorder/create` | `{diagnosis, role}` → 工单（幂等） |
| GET | `/workorder/{id}` | 工单详情 |
| GET | `/workorder/{id}/trace` | 诊断-审批-派工-执行追溯 |
| POST | `/workorder/{id}/approve` | `{technician_id, supervisor}` 主管确认派工 |
| POST | `/workorder/{id}/feedback` | `{feedback, technician_id}` 维修反馈 |
| POST | `/workorder/{id}/review` | `{reviewer, decision, comment}` 专家审核 |
| POST | `/workorder/{id}/promote` | 知识飞轮沉淀（需已审核通过） |

工单状态机：

```
待创建 → 待审批 → 已派工 → 维修中 → 待审核 → 已关闭
              ↘ 待专家复核（低置信度） ↗
```

## 5. 工具（MCP）

`GET /tools` 返回：

```json
[{"name": "scada.query_points", "description": "查询工业现场 SCADA 实时测点（只读）…", "inputSchema": {"type": "object", "required": ["xids"]}, "annotations": {"requiresApproval": false, "permission": "read"}}]
```

`POST /tools/{name}/call`

```json
{"params": {"part_no": "SP-INV-IGBT-03", "site": "华东"}, "role": "technician", "approved_by": null}
```

错误码：

| error_code | 含义 |
|---|---|
| `TOOL_NOT_FOUND` | 工具不存在 |
| `PARAM_INVALID` | 参数不符合 inputSchema |
| `UNAUTHORIZED` | 角色权限不足 |
| `APPROVAL_REQUIRED` | 写操作缺少审批人 |
| `TOOL_EXEC_ERROR` | 执行异常（结构化返回，不抛堆栈） |

## 6. 指标

`GET /metrics` 返回 `data/eval/acceptance_result.json` 的 15 项指标、15 个动作、9 条否决项。

## 7. 数据状态约定

| 字段 | 取值 | 含义 |
|---|---|---|
| `data_status` | REAL / MOCK / MIXED | 本响应中的现场/业务数据真实程度 |
| `stock_data_status` | MOCK / REAL / UNKNOWN | ERP 库存数据状态 |
| `evidence_sources[].data_status` | REAL / MOCK / HISTORICAL / KNOWLEDGE | 单条证据状态 |

任何 `MOCK` 数据不得表述为"实时实测"；`UNKNOWN` 库存必须阻断自动派工。
