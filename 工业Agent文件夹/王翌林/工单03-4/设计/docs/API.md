# 工单03-4 接口文档

- Base URL：`http://127.0.0.1:8034`
- 统一响应：`{"code": 0, "message": "ok", "data": {...}}`
- 业务错误：`{"code": "PERMISSION_DENIED", "message": "...", "data": {...}, "retryable": false}`，
  HTTP 状态码与错误码同时表达语义。
- Swagger：`/docs`；健康检查：`/health`。

## 1. 接口清单

| 方法 | 路径 | 说明 | 权限 |
|---|---|---|---|
| GET | `/health` | 健康检查与存储后端 | 公开 |
| GET | `/api/v1/metrics` | 工单/ERP/派工/知识/MCP 指标 | 公开 |
| POST | `/api/v1/workorders` | 由诊断 JSON 建单 | supervisor/admin |
| POST | `/api/v1/workorders/preview` | 建单预检（不落库） | 公开 |
| GET | `/api/v1/workorders` | 工单列表 | 公开 |
| GET | `/api/v1/workorders/{id}` | 工单详情 + 状态流水 + 审批 + 事件 | 公开 |
| POST | `/api/v1/workorders/{id}/modify` | 修改待创建/待审批工单 | supervisor/admin |
| POST | `/api/v1/workorders/{id}/cancel` | 取消工单 | supervisor/admin |
| POST | `/api/v1/workorders/{id}/dispatch/recommend` | 库存预检 + 推荐 + 建审批单 | supervisor/admin |
| POST | `/api/v1/workorders/{id}/dispatch/approve` | 主管审批并派工 | supervisor/admin |
| POST | `/api/v1/workorders/{id}/dispatch/reject` | 驳回派工 | supervisor/admin |
| POST | `/api/v1/workorders/{id}/start` | 开工（维修中） | 被派技师 |
| POST | `/api/v1/workorders/{id}/feedback` | 提交维修反馈 | 被派技师 |
| POST | `/api/v1/workorders/{id}/review` | 专家审核 | expert/admin |
| POST | `/api/v1/workorders/{id}/knowledge/ingest` | 知识沉淀 | expert/admin |
| GET | `/api/v1/spares/query` | ERP 备件库存查询 | 公开 |
| POST | `/api/v1/eam/v1/workorder/create_and_dispatch` | EAM 入站建单派工（需令牌） | 网关 |
| GET | `/api/v1/approvals` | 待审批列表 | 公开 |
| GET | `/api/v1/knowledge/versions` | 知识版本与异常队列 | 公开 |
| POST | `/api/v1/knowledge/rollback` | 知识回滚 | expert/admin |
| GET | `/api/v1/tools` | MCP 工具清单 | 公开 |
| POST | `/api/v1/mcp` | MCP JSON-RPC | 按工具 |
| POST | `/api/v1/demo/closed-loop` | 一键闭环演示 | 公开 |

## 2. 建单

`POST /api/v1/workorders`

```json
{
  "diagnosis": {
    "source": "03-3-Diagnosis-Agent",
    "site_id": "华东",
    "fault_classification": {
      "device_id": "EQ-PORT-CRANE-03",
      "device_name": "港口3#门式起重机主起升机构",
      "fault_type": "主起升变频器过流故障",
      "fault_code": "ERR04",
      "root_cause": [{"candidate": "变频器直流母线电容老化导致过流保护",
                      "status": "待检测确认", "support": ["案例22"], "confidence": 0.84}],
      "system": "电气控制系统",
      "location": "主起升变频柜"
    },
    "confidence_score": 0.91,
    "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 22"}],
    "repair_steps_with_safety": [
      {"step_order": 1, "is_safety_warning": true,
       "action": "【强制高压 LOTO】切断进线电源，挂牌上锁，逐相验电"}
    ],
    "required_spares": [{"part_no": "SP-DRV-VFD-G120-5K5", "part_name": "变频器", "quantity": 1}],
    "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1",
                                  "assignee_skill_required": "高压电工证"}
  },
  "site_id": "华东",
  "actor": {"user_id": "S-9001", "name": "维修主管", "role": "supervisor", "site": "华东"}
}
```

成功响应（节选）：

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "workorder": {
      "workorder_id": "WO-20261130-East_China-0001",
      "workorder_no": "WO-20261130-East_China-0001",
      "status": "待创建",
      "site_id": "华东",
      "fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_code": "ERR04"},
      "confidence_score": 0.91,
      "required_spares": [{"part_no": "SP-DRV-VFD-G120-5K5",
                           "stock_status": "PENDING_CHECK"}],
      "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1"},
      "dispatch": {"strategy": "manual_confirm", "status": "NONE"},
      "audit": {"requires_senior_review": false,
                "idempotency_key": "b7f...", "schema_version": "workorder-schema-1.0.0"}
    },
    "idempotent_replay": false,
    "requires_senior_review": false
  }
}
```

错误：

- 422 `INVALID_ARGUMENT`：字段类型/枚举错误；
- 409 `WORKORDER_BLOCKED`：证据缺失/安全首步缺失/脏数据，`data.reasons` 列出全部原因；
- 403 `PERMISSION_DENIED`：角色或基地越权，同时写越权告警。

## 3. 库存查询

`GET /api/v1/spares/query?part_no=SP-INV-IGBT-03&site_id=华东&quantity=1`

```json
{
  "code": 0, "message": "ok",
  "data": {
    "part_no": "SP-INV-IGBT-03", "site_id": "华东", "found": true,
    "name": "IGBT 模块", "local_stock": 0, "safety_stock": 2,
    "bin_location": null, "is_shortage": true, "below_safety_stock": true,
    "shortage_quantity": 1, "stock_status": "SHORTAGE", "allow_dispatch": false,
    "block_reason": "本地库存 0 < 需求 1，需跨仓调拨或等待到货",
    "cross_warehouse": [
      {"site": "South_China", "stock": 12, "eta_days": 1.5},
      {"site": "Southwest_China", "stock": 3, "eta_days": 2.0}
    ],
    "stock_data_status": "MOCK", "source": "ERP-MOCK",
    "contract_version": "erp-spare-contract-1.0.0",
    "timestamp": "2026-11-30T09:36:40+08:00", "latency_ms": 39.5
  }
}
```

ERP 异常时：

```json
{"part_no": "SP-INV-IGBT-03", "local_stock": null, "is_shortage": null,
 "stock_status": "UNKNOWN", "stock_data_status": "UNKNOWN", "allow_dispatch": false,
 "block_reason": "ERP 接口异常，库存状态未知，禁止自动派工",
 "errors": ["local:TimeoutError:..."]}
```

## 4. 派工推荐与审批

### 4.1 推荐

`POST /api/v1/workorders/{id}/dispatch/recommend`

```json
{"actor": {"user_id": "S-9001", "role": "supervisor", "site": "华东"}}
```

```json
{
  "code": 0, "data": {
    "blocked": false,
    "workorder_id": "WO-20261130-East_China-0001",
    "recommendations": [
      {"technician_id": "T-1003", "name": "王工（示例）", "score": 0.879,
       "breakdown": {"S_skill": 1.0, "E_experience": 0.847, "W_workload": 0.667,
                     "L_location": 0.92},
       "match_reason": "ERR04 维修匹配：持有高压电工证；技能命中：变频器、IGBT；负荷 1/3；距设备 0.8km"}
    ],
    "excluded": [
      {"technician_id": "T-1001", "reasons": ["缺少必需资质：高压电工证"]},
      {"technician_id": "T-1005", "reasons": ["当前不在排班（非当班）"]}
    ],
    "approval": {"approval_id": "AP-...", "status": "PENDING", "action": "create_and_dispatch"},
    "requires_human_approval": true
  }
}
```

阻断时：`blocked=true`，`block_reasons` 含「库存状态未知」「本地缺件」「置信度 < 0.75」
「尚未完成 ERP 库存查询」，且 **不生成审批单**。

### 4.2 审批派工

`POST /api/v1/workorders/{id}/dispatch/approve`

```json
{"approval_id": "AP-...", "technician_id": "T-1003", "comment": "同意派工",
 "actor": {"user_id": "S-9001", "role": "supervisor", "site": "华东"}}
```

```json
{
  "code": 0, "data": {
    "workorder": {"status": "已派工", "assigned_technician_id": "T-1003"},
    "approval": {"status": "APPROVED", "approver": "S-9001",
                 "decided_at": "2026-11-30T09:36:40+08:00", "comment": "同意派工"},
    "eam": {"eam_workorder_no": "EAM-WO-20261130-0001", "status": "ASSIGNED",
            "data_status": "MOCK"},
    "dispatch": {"status": "ASSIGNED", "assigned_technician_name": "王工（示例）",
                 "approval_token": "AT-..."}
  }
}
```

`technician_id` 不在推荐名单、非当班或工单状态不符 → 403/409。

## 5. 反馈与审核

### 5.1 提交反馈

`POST /api/v1/workorders/{id}/feedback`

```json
{
  "actor": {"user_id": "T-1003", "role": "technician", "site": "华东"},
  "feedback": {
    "workorder_id": "WO-20261130-East_China-0001",
    "actual_fault": {"fault_type": "主起升变频器过流故障",
                     "confirmed_root_cause": "变频器直流母线电容老化导致过流保护"},
    "repair_record": {"actual_steps": ["执行 LOTO 停电挂牌", "更换变频器", "带载试运行"],
                      "actual_spares": [{"part_no": "SP-DRV-VFD-G120-5K5", "quantity": 1}],
                      "actual_hours": 3.2},
    "photos": ["data/uploads/err04_01.jpg"],
    "report_files": ["data/uploads/err04_report.pdf"],
    "trial_run_result": "带载运行 15 分钟正常，电流 28A",
    "technician_feedback": "维修完成，设备运行正常",
    "expert_review": {"status": "PENDING"}
  }
}
```

```json
{"code": 0, "data": {"status": "待审核", "mismatch": false,
                     "feedback": {"expert_review": {"status": "PENDING"}}}}
```

### 5.2 专家审核

`POST /api/v1/workorders/{id}/review`

```json
{"action": "PASS", "comment": "记录完整，同意入库",
 "actor": {"user_id": "E-8001", "role": "expert", "site": "华东"}}
```

```json
{"code": 0, "data": {"status": "已关闭", "knowledge_eligible": true,
                     "review": {"status": "APPROVED", "reviewer": "E-8001",
                                "mismatch": false}}}
```

`action` 可选：`PASS / RETURN / SUPPLEMENT / REJECT`。

## 6. 知识沉淀与回滚

`POST /api/v1/workorders/{id}/knowledge/ingest`

```json
{"actor": {"user_id": "E-8001", "role": "expert", "site": "华东"},
 "commit_sha": "c0ffee1"}
```

成功：

```json
{"code": 0, "data": {
  "status": "PUBLISHED", "version": "v0.1.1",
  "case": {"case_id": "KC-...", "confirmed_root_cause": "...",
           "measures": ["...", "..."], "commit_sha": "c0ffee1", "version": "v0.1.1"},
  "regression": {"samples": 4, "hit_at_3": 1.0, "hit_at_1": 1.0,
                 "threshold": 0.8, "passed": true},
  "workorder_id": "WO-..."
}}
```

未审核/回归失败：

```json
{"code": 0, "data": {"status": "REJECTED", "reason": "未满足入库条件：状态=待审核，专家审核=PENDING；未经审核通过的数据不得进入知识库"}}
```

```json
{"code": 0, "data": {"status": "ROLLED_BACK", "version": "v0.1.1",
                     "regression": {"hit_at_3": 0.25, "passed": false}}}
```

`POST /api/v1/knowledge/rollback`：

```json
{"target_version": "v0.1.0"}
```

## 7. MCP

`GET /api/v1/tools` 返回 6 个工具及 `requiresApproval`。

`POST /api/v1/mcp`（JSON-RPC 2.0）：

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
```

```json
{"jsonrpc": "2.0", "id": 1,
 "result": {"tools": [{"name": "erp.query_spare_inventory",
                        "description": "...", "inputSchema": {...},
                        "requiresApproval": false}]}}
```

`tools/call`：

```json
{"jsonrpc": "2.0", "id": 2, "method": "tools/call",
 "params": {"name": "eam.create_and_dispatch",
            "arguments": {"workorder_id": "WO-...", "technician_id": "T-1003",
                          "approval_id": "AP-...", "approval_token": "AT-..."},
            "approval_token": "AT-...",
            "actor": {"user_id": "S-9001", "role": "supervisor", "site": "华东"}}}
```

错误码：`INVALID_ARGUMENT`、`APPROVAL_REQUIRED`、`PERMISSION_DENIED`、
`TIMEOUT`、`UPSTREAM_ERROR`、`NOT_FOUND`、`INVALID_STATE_TRANSITION`。

## 8. 闭环演示

`POST /api/v1/demo/closed-loop`

```json
{"scenario": "success"}
```

返回 `steps`（建单 → ERP → 推荐 → 派工 → 开工 → 反馈 → 审核 → 知识）、
`final_status`、`knowledge`、`status_history`。`scenario=shortage` 返回 `blocked=true`
与调拨草稿。

## 9. 错误码约定

| 错误码 | HTTP | 含义 |
|---|---|---|
| INVALID_ARGUMENT | 422 | 入参/Schema 校验失败 |
| WORKORDER_BLOCKED | 409 | 证据/安全/脏数据拦截建单 |
| INVALID_STATE_TRANSITION | 409 | 非法状态流转 |
| PERMISSION_DENIED | 403 | 角色/基地/资质越权（写告警） |
| APPROVAL_REQUIRED | 428 | 写操作缺少或无效审批令牌 |
| NOT_FOUND | 404 | 资源不存在 |
| TIMEOUT | 504 | 上游超时（可重试） |
| UPSTREAM_ERROR | 502 | 上游错误（可重试） |
