# 接口文档（API Reference）

> 版本 v1.0.0 ｜ Base URL `http://<host>:8010` ｜ 全部 JSON 信封 `{code, message, data, request_id}` ｜ 鉴权 `Authorization: Bearer <token>`

## 0. 通用约定

| 项 | 说明 |
|---|---|
| 协议 | HTTPS（生产）/ HTTP（内网调试），Content-Type: application/json |
| 鉴权 | Header `Authorization: Bearer <token>`；写操作需主管级 token |
| 请求 ID | 每次请求生成 `request_id`，全链路透传，日志可追溯 |
| 错误码 | 0 成功；40001 参数错误；40101 未鉴权；40301 越权；42201 安全红线拦截；50001 内部错误 |
| 服务端口 | api_gateway 8010 / rgr_service 8123 / Streamlit 工作台 8501 |

---

## 1. 网关服务 api_gateway.py（端口 8010）

### 1.1 `GET /health`
健康检查。返回 `{"status":"ok","version":"v1.0.0","services":{...}}`。

### 1.2 `POST /api/diagnose` — 故障诊断（核心入口）
请求：
```json
{"query": "主起升汇川变频器跳红灯报04，设备启动不了", "session_id": "optional"}
```
响应：
```json
{"code":0,"request_id":"...","data":{
  "device":"变频器","fault_code":"ERR04",
  "root_cause":"IGBT模块过热（散热风道堵塞）",
  "solution":"清理风道+更换IGBT","spare_parts":["SP-INV-IGBT-03"],
  "confidence":0.86,"evidence_sources":["retrieve","scada","graph","history"],
  "safety_first":"停电-验电-挂牌-LOTO","output_gate":{"passed":true},
  "review_status":"AUTO_APPROVED"}}
```
业务规则：置信度 <0.75 → `review_status=HUMAN_REVIEW`，不自动建单；安全红线命中 → code 42201。

### 1.3 `POST /api/workorder/create` — 创建工单（写操作，需审批）
请求：诊断六要素 JSON（device/phenomenon/root_cause/solution/spare_parts/technician）。
响应：成功返回 `wo_id`；同 ID 重试返回 `idempotent:true` 不重复建单；置信度不足/证据缺失 → 拒绝。

### 1.4 `POST /api/workorder/dispatch` — 审批派工（写操作，需主管 token）
请求：`{"workorder_id":"WO-...","technician_id":"T-001","approver":"supervisor01"}`
响应：未授权 → `40301` + `alarm:true`；缺件未调拨 → 阻断；资质不符 → 硬过滤拒绝。

### 1.5 `GET /api/workorder/{wo_id}` — 查工单状态与审计轨迹
返回工单实体 + 状态流转日志（wo_logs）。

---

## 2. 检索服务 rgr_service.py（端口 8123）

### 2.1 `GET /health`

### 2.2 `POST /api/retrieve` — 混合检索
请求：
```json
{"query": "电机嗡嗡响不转还发烫", "top_k": 3, "use_graph": true}
```
响应：
```json
{"code":0,"data":{"results":[
  {"chunk_id":"CASE-14","text":"...","score":0.89,"source":"故障库/50案例.md"}],
  "rewrite":"异步电动机轴承 inspection","latency_ms":173,
  "config_version":"RGR-v1.0"}}
```
流水线：黑话改写→Dense/BM25 并发→RRF→短码保护→精排→图谱增强。

### 2.3 `POST /api/qa` — 检索+LLM 作答
请求：`{"query":"...","top_k":3}`。响应：`{"answer":"...","contexts":[...],"request_id":"..."}`。

---

## 3. MCP 工具服务 mcp_tools_server.py（JSON-RPC 1.0，stdio）

### 3.1 `tools/list` — 工具发现
返回 4 个工具，每个含 `name / description / inputSchema / requiresApproval`：

| 工具名 | 描述 | 需审批 |
|---|---|---|
| `scada_query_points` | 查 SCADA 测点温度/电流 | 否 |
| `erp_query_spare_inventory` | 查备件库存/跨仓调拨 | 否 |
| `eam_dispatch_workorder` | 派工到技师 | 是 |
| `kb_sediment_case` | 维修案例沉淀入库 | 是 |

### 3.2 `tools/call` — 工具调用
请求：`{"method":"tools/call","params":{"name":"erp_query_spare_inventory","arguments":{"part_no":"SP-INV-IGBT-03","site_id":"East_China"}}}`
响应：`{"result":{"ok":true,"local_stock":0,"cross_warehouse":[{"site":"South_China","stock":12}]}}`。
写操作未授权 → `{"code":"NEED_APPROVAL","note":"需人工审批后方可执行"}`。

---

## 4. SCADA-LTS 对接接口（外部系统）

依据 `Scada-LTS 接口契约.json`，字段级契约见下表：

| 端点 | 方法 | 用途 | 超时/重试 |
|---|---|---|---|
| `/api/point/list` | GET | 拉测点列表 | 5s / 2 次 |
| `/api/point/value?xid=..` | GET | 读实时值 | 5s / 2 次 |
| `/api/alarm/active` | GET | 活动报警 | 5s / 2 次 |

降级：超时或异常返回 `{"degraded":true,"source":"MOCK","value":...}`，Agent 侧标记 `evidence_sources` 含 `MOCK` 前缀，绝不静默当真实值。

---

## 5. 前端原型接口对照（附件原型界面）

| 原型界面 | 对应后端接口 |
|---|---|
| 工业检索诊断平台 | `/api/retrieve` + `/api/qa` |
| 港口设备诊断平台 | `/api/diagnose` |
| 智能运维工单详情 | `/api/workorder/create` + `/{wo_id}` |
| 图谱平台 | kbp_graph Cypher 导出 |

---

## 6. 接口验收口径

- 全部接口经 `eval_gate.py` 门禁：Agent 六字段完整率 1.0、注入 0 泄漏。
- 鉴权/越权/幂等/审批四类边界均有评测用例（`eval_workorder.py`）。
- 该文档与 `研发/*.py` 实际路由 1:1 对齐，改代码须同步更新本文档。
