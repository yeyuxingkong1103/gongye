# 工单03-3 HTTP 接口文档

服务：`wo033-diagnosis-agent`（FastAPI），默认 `http://127.0.0.1:8033`，
交互式文档 `http://127.0.0.1:8033/docs`（Swagger UI）、`/redoc`。

统一响应包裹：

```json
{"code": 0, "message": "ok", "data": {}}
```

- `code=0` 表示业务成功；HTTP 404 用于资源不存在（如 session/trace 未找到）。
- 所有时间均为 ISO-8601（`+08:00`），Token 为近似值（中文按字符估算）。
- 所有 MOCK 数据均在字段中显式标记 `data_status=MOCK` 或 `source=MOCK_*`。

---

## 1. 健康检查

### GET /health

**响应示例**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "status": "up",
    "service": "wo033-diagnosis-agent",
    "config_version": "wo033-single-77b224b1",
    "prompt": "diagnosis-prompt-v1",
    "schema_sha1": "178b7bf846e1210a29676cde52f04da659598134",
    "llm": "mock",
    "rag": "wo032-graphrag",
    "scada_mode": "MOCK",
    "checkpoint": {"backend": "async-sqlite", "path": "data/store/checkpoints_single.db"}
  }
}
```

---

## 2. 故障诊断

### POST /api/v1/diagnose

**Request Body**

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `query` | string | 是 | - | 故障描述 / 工单文本 |
| `session_id` | string | 否 | 自动生成 | 会话 ID，等于 Checkpoint `thread_id`；复用即多轮 |
| `device_id` | string | 否 | 自动推断 | 设备编号，如 `EQ-PORT-CRANE-03` |
| `user_role` | string | 否 | `technician` | `technician` / `supervisor` / `admin` |
| `architecture` | string | 否 | `single` | `single` / `multi` |
| `mode` | string | 否 | `interactive` | `interactive`（人工 interrupt）/ `eval`（自动放行） |
| `prompt_mode` | string | 否 | `none` | `none` / `compress` / `compress+cache` |
| `scenario` | string | 否 | `err04_overheat` | MOCK SCADA 场景：`err04_overheat` / `normal` / `stale` / `bad_quality` / `timeout` |
| `ocr_text` | string | 否 | `""` | 上传照片 OCR 文本（按不可信数据隔离） |
| `component_id` | string | 否 | `""` | 元件型号（用于备件候选） |

**Request 示例**

```json
{
  "query": "主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？",
  "session_id": "S-DEMO-001",
  "device_id": "EQ-PORT-CRANE-03",
  "user_role": "technician",
  "architecture": "single",
  "mode": "interactive",
  "prompt_mode": "none",
  "scenario": "err04_overheat"
}
```

**Response 示例（WAITING_REVIEW：低置信度 / 高风险）**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "status": "WAITING_REVIEW",
    "session_id": "S-DEMO-001",
    "trace_id": "TR-0f3c9a7d2b6e4185",
    "interrupt": [
      {"value": {
        "session_id": "S-DEMO-001",
        "device_id": "EQ-PORT-CRANE-03",
        "reasons": ["LOW_CONFIDENCE", "HIGH_RISK"],
        "confidence": 0.62,
        "threshold": 0.75,
        "high_risk": true,
        "diagnosis_draft": {"...": "见下 output.diagnosis"},
        "required_role": "supervisor"
      }, "id": "intr-1"}
    ],
    "state": {
      "session_id": "S-DEMO-001", "device_id": "EQ-PORT-CRANE-03",
      "steps": 13, "tool_calls": 4, "budget_exceeded": false,
      "current_node": "human_review", "review_required": true,
      "review": {"status": "PENDING", "reasons": ["LOW_CONFIDENCE", "HIGH_RISK"]},
      "confidence": {"score": 0.62, "threshold": 0.75, "review_required": true},
      "safety": {"compliant": true, "high_risk": true, "violations": []},
      "final_status": "RUNNING", "handoff_count": 0, "handoffs": [], "errors": []
    },
    "checkpoint": {"backend": "async-sqlite", "path": "data/store/checkpoints_single.db"}
  }
}
```

**Response 示例（COMPLETED：模式 `eval` 或审核通过）**

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "status": "COMPLETED",
    "session_id": "S-DEMO-002",
    "trace_id": "TR-7ab21c9e4d0f3351",
    "output": {
      "diagnosis": {
        "fault_classification": {
          "device_id": "EQ-PORT-CRANE-03",
          "fault_type": "变频器 ERR04 加速运行过电流",
          "fault_code": "ERR04",
          "root_cause": [
            {"candidate": "IGBT 模块散热不良/异常", "status": "待检测确认",
             "support": ["IGBT 温度 88℃ 超阈值 75℃"], "confidence": 0.62}
          ]
        },
        "confidence_score": 0.62,
        "evidence_sources": [
          {"source": "50个故障案例库.md", "section": "案例14",
           "evidence_type": "HISTORICAL_CASE", "source_type": "KNOWLEDGE"},
          {"source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP", "value": 88.0,
           "unit": "℃", "quality": "GOOD", "data_status": "MOCK",
           "evidence_type": "SCADA", "source_type": "KNOWLEDGE"}
        ],
        "repair_steps_with_safety": [
          {"step_order": 1, "is_safety_warning": true,
           "action": "执行停电→验电→放电→挂接地线→挂牌上锁（一人一锁一钥匙）……",
           "rule_ids": ["RED-01", "RED-03", "RED-04", "RED-05", "RED-06"]},
          {"step_order": 2, "is_safety_warning": false,
           "action": "测量 IGBT 模块与散热器温度，检查风扇与风道", "rule_ids": []}
        ],
        "required_spares": [
          {"part_no": "SP-INV-IGBT-03", "quantity": 1, "stock_status": "PENDING_CHECK"}
        ],
        "estimated_hours_and_level": {
          "estimated_hours": 2.5, "urgency_level": "P1",
          "assignee_skill_required": "持高压电工证 + 变频器/IGBT 更换经验"
        }
      },
      "meta": {
        "trace_id": "TR-7ab21c9e4d0f3351", "session_id": "S-DEMO-002",
        "device_id": "EQ-PORT-CRANE-03", "steps": 13, "tool_calls": 4,
        "max_steps": 20, "max_tool_calls": 15, "budget_exceeded": false,
        "confidence": {"score": 0.62, "threshold": 0.75, "review_required": true},
        "safety": {"compliant": true, "high_risk": true},
        "review": {"status": "AUTO_EVAL_APPROVED", "reasons": ["LOW_CONFIDENCE"]},
        "review_required": true,
        "prompt": {"mode": "none", "prompt_tokens": 4123,
                    "evidence_compression_ratio": 1.0},
        "model": {"backend": "mock", "model": "mock-industrial-diagnosis-v1",
                   "prompt_version": "diagnosis-prompt-v1",
                   "prompt_sha1": "599e08e585ba52a59988e9a74a1f3f14e53ddcef",
                   "schema_sha1": "178b7bf846e1210a29676cde52f04da659598134",
                   "commit_sha": "no-git"},
        "data_sources": {"total": 8, "good": 8, "bad": 0, "stale": 0,
                          "data_status": "MOCK"},
        "dispatch_allowed": false, "can_enter_03_4": false,
        "final_status": "WAITING_REVIEW",
        "handoffs": [], "handoff_count": 0
      }
    },
    "state": {"...": "同 WAITING_REVIEW 的 state，final_status=WAITING_REVIEW"},
    "checkpoint": {"backend": "async-sqlite"}
  }
}
```

> `output.diagnosis` 严格符合 `设计/configs/schema/diagnosis_schema.json` 六字段；
> `meta` 仅用于可观测与验收，不属于业务 Schema。

**多 Agent 请求**：把 `architecture` 设为 `multi`；`output.meta` 额外包含
`architecture="multi-agent"`、`supervisor`、`agents`、`handoffs`、`handoff_count`、
`agent_context_complete`。

---

## 3. 人工审核与恢复

### POST /api/v1/sessions/{session_id}/resume

对 `WAITING_REVIEW` 会话提交审核结论，LangGraph 以 `Command(resume=decision)` 从
Checkpoint 继续执行。

**Request Body**

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `reviewer` | string | `主管` | 审核人 |
| `role` | string | `supervisor` | `supervisor/admin/主管/管理员` 才视为真实批准 |
| `approved` | bool | `true` | 通过/拒绝 |
| `comment` | string | `""` | 审核意见 |
| `architecture` | string | `single` | 与首次诊断一致 |

**Response**：同 `/diagnose`，`status` 为 `COMPLETED` 或 `REVIEW_REJECTED`；
`output.meta.dispatch_allowed=true` 仅当「安全合规 + 已获主管批准 + 未越权」同时满足。

```json
{
  "code": 0, "message": "ok",
  "data": {
    "status": "COMPLETED",
    "session_id": "S-DEMO-001",
    "output": {"diagnosis": {"...": "..."}, "meta": {"dispatch_allowed": true, "can_enter_03_4": true}},
    "state": {"review": {"status": "APPROVED", "reviewer": "张主管", "role": "supervisor"}}
  }
}
```

### GET /api/v1/sessions/{session_id}

查询会话当前 State 快照（`next` 为待执行节点，可判断是否停在人工审核）。

```json
{"code": 0, "message": "ok", "data": {
  "session_id": "S-DEMO-001",
  "meta": {"architecture": "single", "mode": "interactive", "prompt_mode": "none",
            "scenario": "err04_overheat", "status": "WAITING_REVIEW", "trace_id": "TR-..."},
  "next": ["human_review"],
  "values": {"...": "完整 DiagnosisState"}
}}
```

---

## 4. 运行指标与 Trace

### GET /api/v1/metrics

```json
{"code": 0, "message": "ok", "data": {
  "runtime": {"config_name": "single", "config_version": "wo033-single-77b224b1",
               "llm": {"backend": "mock", "model": "mock-industrial-diagnosis-v1", "guided": true},
               "rag_backend": "wo032-graphrag", "scada_mode": "MOCK",
               "storage": {"redis": {"configured": false}, "mongodb": {"configured": false},
                            "mysql": {"configured": false}, "scada": {"mode": "MOCK"},
                            "mock_policy": "MOCK 数据均在响应与证据中标记 data_status=MOCK"}},
  "cache": {"prefix": {"hits": 0, "misses": 0}, "semantic": {"hits": 0, "saved_tokens": 0}},
  "memory": {"short": {"backend": "memory-ttl", "active_keys": 0},
              "episodic": {"backend": "jsonl-collection"},
              "long_term": {"backend": "sqlite", "total": 6, "active": 6}},
  "guard": {"checked": 12, "blocked": 3},
  "scada": "MOCK", "session_count": 1
}}
```

### GET /api/v1/traces/{trace_id}

返回该 Trace 的完整 span 列表与汇总（节点名、起止时间、耗时、状态、Token、证据摘要）。

```json
{"code": 0, "message": "ok", "data": {
  "trace_id": "TR-7ab21c9e4d0f3351",
  "duration_ms": 2210.4, "span_count": 14, "error_spans": 0,
  "tokens": {"input": 3532, "output": 1983, "total": 5515},
  "spans": [
    {"trace_id": "TR-...", "span_id": "8f2c...", "parent_span_id": "",
     "name": "input_guard", "node": "input_guard", "start_time": "2026-11-30T08:50:01+08:00",
     "end_time": "2026-11-30T08:50:01+08:00", "duration_ms": 0.8, "status": "OK",
     "tokens": {"input": 0, "output": 0}, "attributes": {"mode": "eval"},
     "evidence_summary": "injections=0"},
    {"name": "rag", "duration_ms": 180.2, "evidence_summary": "hits=3 graph=True",
     "tokens": {"input": 0, "output": 0}, "status": "OK"}
  ]
}}
```

---

## 5. SCADA / 记忆 / 安全 / 评测

### GET /api/v1/scada/points

| 查询参数 | 默认 | 说明 |
|---|---|---|
| `device_id` | `EQ-PORT-CRANE-03` | 仅已接入测点设备适用 |
| `scenario` | `err04_overheat` | MOCK 场景 |

```json
{"code": 0, "message": "ok", "data": {
  "applicable": true, "device_id": "EQ-PORT-CRANE-03", "data_status": "MOCK",
  "scada_mode": "MOCK", "degraded": false,
  "quality_summary": {"total": 8, "good": 8, "bad": 0, "stale": 0, "unavailable": 0, "fallback": 0},
  "points": [
    {"xid": "DP_INVERTER_01_TEMP", "name": "IGBT散热温度", "value": 88.0, "unit": "℃",
     "quality": "GOOD", "timestamp": 1796000000000, "age_s": 1.0, "data_status": "MOCK",
     "threshold": {"min": null, "max": 75.0}, "status": "HIGH",
     "attempts": 1, "elapsed_ms": 7.2, "degraded": false, "errors": []}
  ],
  "alarms": [{"code": "ERR04", "message": "加速运行过电流", "level": "MAJOR",
               "xid": "DP_CRANE_ALARM_CODE", "dataStatus": "MOCK"}],
  "cross_check": {"consistency": "CONFLICT",
                   "violations": ["IGBT散热温度(DP_INVERTER_01_TEMP)=88.0℃ 超出阈值[None, 75]"],
                   "checks": [{"check": "三相电流不平衡度", "value": 7.77, "unit": "%",
                                "limit": "≤10%", "passed": true}],
                   "bad_quality_points": [], "alarm_codes": ["ERR04"]},
  "timing": {"wall_ms": 16.5, "concurrency": 8, "avg_point_ms": 7.1, "attempts": 8},
  "note": "SCADA 为 MOCK 教学数据，已在证据与输出中标记 data_status=MOCK"
}}
```

### POST /api/v1/memory/query

**Request**

```json
{"session_id": "S-API", "device_id": "EQ-PORT-CRANE-03",
 "query": "ERR04 过温", "fault_code": "ERR04"}
```

**Response**：三层记忆命中，所有条目带 `source_type=MEMORY` 与 `memory_tier`。

```json
{"code": 0, "message": "ok", "data": {
  "short_term": {"source_type": "MEMORY", "memory_tier": "short_term",
                  "data": {"messages": [{"role": "user", "content": "ERR04 过温"}]}},
  "episodic": [{"source_type": "MEMORY", "memory_tier": "episodic",
                 "session_id": "S-API", "summary": "ERR04 排查：IGBT 过温"}],
  "long_term": [{"memory_id": "MEM-9146db84885b", "entity_id": "EQ-PORT-CRANE-03",
                  "memory_type": "device_case", "score": 0.6485,
                  "source_type": "MEMORY", "memory_tier": "long_term"}],
  "memory_hits": [{"memory_id": "MEM-9146db84885b", "summary": "加速运行过电流", "score": 0.6485}],
  "stats": {"policy": {"write_requires_review": true}}
}}
```

### GET /api/v1/safety/rules

```json
{"code": 0, "message": "ok", "data": {
  "version": "safety-ruleset-v1",
  "rules": [{"rule_id": "RED-03", "title": "停电作业五步一步不缺",
              "loto_steps": ["停电", "验电", "放电", "挂接地线", "挂牌上锁"],
              "severity": "MUST"}],
  "high_risk": [{"condition_id": "HR-HV", "name": "高压/变频器母线电容作业",
                  "requires_supervisor_approval": true}]
}}
```

### GET /api/v1/eval/summary

汇总 `data/eval/*.json` 的聚合指标（单体/多 Agent/成本/注入/SCADA/记忆/性能）。

```json
{"code": 0, "message": "ok", "data": {
  "eval_single": {"count": 105, "accuracy": 0.7429, "schema_compliance": 1.0,
                   "avg_latency_ms": 2191.02, "avg_cost_cny": 0.0254},
  "eval_multi": {"count": 105, "accuracy": 0.81, "avg_handoffs": 3.0},
  "injection_report": {"before_defense": {"rate": 1.0}, "after_defense": {"rate": 0.0}}
}}
```

---

## 6. 错误码

| HTTP | 场景 | 说明 |
|---|---|---|
| 200 | 业务成功 | 即使诊断结果为 `SAFETY_BLOCKED`/`WAITING_REVIEW`，HTTP 仍为 200 |
| 404 | session / trace 不存在 | `{"detail": "session 不存在"}` |
| 422 | 参数校验失败 | Pydantic 返回字段级错误（如 `mode` 枚举非法） |
| 500 | 未捕获异常 | 节点内部异常会先重试并写入 `errors`/Trace；仍失败才 500 |

## 7. 调用时序（ERR04 人工审核闭环）

```text
Client                        API                      LangGraph / Agent
  |-- POST /diagnose ---------->|                              |
  |                            |-- ainvoke(State) ----------->| 16 节点执行
  |                            |<-- __interrupt__(payload) ---| 低置信/高风险
  |<-- 200 WAITING_REVIEW -----|                              |
  |-- POST /resume(approved) ->|                              |
  |                            |-- Command(resume=decision) ->| human_review → output
  |<-- 200 COMPLETED ----------|                              |
```
