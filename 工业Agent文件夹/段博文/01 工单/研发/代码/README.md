# 工业设备故障智能诊断 Agent · 研发代码

> 工单01 · 研发环节交付物
> 技术栈：Python 3.12 + FastAPI + requests + jsonschema，全部面向对象封装、按功能分文件、单文件 ≤300 行、关键逻辑中文注释。

## 一、目录说明

| 路径 | 内容 |
|---|---|
| `scada_connector/` | Scada-LTS 契约等价访问层：点表、配置、仿真服务、客户端、探针 |
| `erp_eam_mock/` | ERP 备件服务与 EAM 工单服务（含备件库存 JSON、技师花名册） |
| `schemas/` | 4 份 JSON Schema：6 要素工单、EAM 派工请求、SCADA 点值、告警检索 |
| `agent_core/` | 诊断 Agent 核心：安全守卫、诊断服务、编排流水线 |
| `tests/` | pytest 单元测试（14 个用例） |

## 二、启动方式

```powershell
# 1) 安装依赖（已装可跳过，勿联网重装）
python -m pip install -r requirements.txt

# 2) 启动三个服务（任选其一）
cd "..\..\部署"; powershell -ExecutionPolicy Bypass -File start.ps1   # 推荐，日志落 部署/logs
# 或手动分别启动：
cd "研发\代码"
python -m scada_connector.mock_server     # 18080
python -m erp_eam_mock.erp_server         # 18081
python -m erp_eam_mock.eam_server         # 18082

# 3) 契约探针（8 项）
python -m scada_connector.probe

# 4) 单元测试
python -m pytest tests -v
```

首页：

- Scada 点值仪表盘 <http://127.0.0.1:18080/>
- ERP 备件看板 <http://127.0.0.1:18081/>
- EAM 工单看板 <http://127.0.0.1:18082/>

## 三、代码结构

| 文件 | 类 / 职责 | 关键点 |
|---|---|---|
| `scada_connector/datapoints.json` | 点表数据 | 8 个核心测点（三相电流计 1 点，IB/IC 为同组补充），含正常范围/告警阈值/质量位 |
| `scada_connector/config.py` | `ScadaConfig` `ErpConfig` `EamConfig` `Thresholds` `DiagnosisWeights` | 端口/账号/超时/会话周期集中配置；`Thresholds` 做阈值进程内缓存 |
| `scada_connector/mock_server.py` | FastAPI 应用 | 登录/登出、单点/批量取值、告警检索/确认/按点查询、中文仪表盘 |
| `scada_connector/client.py` | `ScadaClient` | Session 复用、25 分钟主动重登、401 自动重登一次、统一 dict + 耗时、异常分级 |
| `scada_connector/probe.py` | `ScadaProbe` | 8 项探查，CLI 打印 + JSON 落盘到 `测试/验收脚本/` |
| `erp_eam_mock/erp_spare_stock.json` | 备件数据 | 27 项真实备件 + 2 项工单示例物料，含跨仓库存与 ETA |
| `erp_eam_mock/erp_server.py` | FastAPI 应用 | 库存查询（`is_shortage` 判定）、调拨草稿、列表页、中文看板 |
| `erp_eam_mock/technician_roster.json` | 技师花名册 | 7 名技师，技能/证书有效期/负荷 |
| `erp_eam_mock/eam_server.py` | FastAPI 应用 | jsonschema 校验 6 要素、置信度分流、技能+负荷派工、状态机流转 |
| `agent_core/safety_guard.py` | `SafetyGuard` | LOTO 五要素 + 15min/<36V 数值 + 危险词黑名单，输出 (passed, issues) 与安全完整度 |
| `agent_core/fault_diagnosis_service.py` | `FaultDiagnosisService` | 黑话归一、案例选择、SCADA 校验、备件核验、派工 |
| `agent_core/pipeline.py` | `DiagnosisPipelineMixin` | `diagnose()` 编排与 trace 计时（拆分保持单文件 ≤300 行） |
| `tests/test_agent_core.py` | 单元测试 | 安全守卫 5、置信度 2、备件 2、Schema 2、黑话归一 3 |

## 四、三个场景复现

> 以下命令在 `研发\代码` 目录执行；PowerShell 中请使用 `curl.exe`（`curl` 是别名会丢参数）。

### 场景 A：ERR04 过流（高置信度自动派工，conf=0.973）

```powershell
# A1 登录拿会话
curl.exe -c cookie.txt -X POST http://127.0.0.1:18080/api/login -H "Content-Type: application/json" -d "{\"username\":\"admin\",\"password\":\"admin\"}"

# A2 批量取测点（IGBT 温度 88℃ 超 85℃ 阈值）
curl.exe -b cookie.txt "http://127.0.0.1:18080/api/point_value/getLatestValues?xids=DP_INVERTER_01_IA,DP_INVERTER_01_TEMP"

# A3 检索 ERR04 告警
curl.exe -b cookie.txt -X POST http://127.0.0.1:18080/api/events/search -H "Content-Type: application/json" -d "{\"alarmLevel\":1,\"status\":\"ACTIVE\",\"keywords\":\"ERR04\"}"

# A4 核备件（IGBT 模块在库）
curl.exe "http://127.0.0.1:18081/api/erp/v1/spare/stock?part_no=SP-INV-IGBT-03&site_id=East_China"
```

一键跑完整链路：

```python
# python -c "from agent_core.fault_diagnosis_service import FaultDiagnosisService as S; import json; r=S().diagnose('变频器跳红灯报04','EQ-PORT-CRANE-03'); print(json.dumps({k:r['eam'].get(k) for k in ('workorder_no','status','dispatch_mode','assignee')}, ensure_ascii=False))"
```

预期：工单号形如 `WO-2025-1127-00N`（首个工单为 001，按创建顺序递增）、`DISPATCHED`、`AUTO`、指派李强（高压电工持证）。

### 场景 B：ERR02 欠压（SCADA 冲突 → 低置信度转人工，conf=0.746）

```powershell
# B1 看母线电压：实测 552V 落在 510~580V 正常区间，与"欠压"根因冲突
curl.exe -b cookie.txt "http://127.0.0.1:18080/api/point_value/getValue/DP_INVERTER_01_DC_VOLT"

# B2 提交低置信度工单（EAM 直接返回 PENDING_EXPERT_REVIEW，不派工）
#    请求体见下方 JSON 片段，可用 python 一行提交，避免 PowerShell 引号转义问题
python -c "import json,requests; d=json.load(open('ticket_low_confidence.json',encoding='utf-8')); print(requests.post('http://127.0.0.1:18082/api/eam/v1/workorder/create_and_dispatch',json=d,timeout=5).json())"
```

> 说明：上面的 `ticket_low_confidence.json` 即下方「请求体」片段（外层包一层 `{"workorder": ...}`），保存到 `研发/代码` 目录即可执行；也可以直接用 `curl.exe -d @ticket_low_confidence.json`。

`ticket_low_confidence.json` 关键片段：

```json
{"workorder": {"fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_type": "变频器直流母线欠压保护", "fault_code": "ERR02", "root_cause": "进线电源瞬时跌落或母线电容容量衰减"},
 "confidence_score": 0.72, "dispatch_mode": "MANUAL_REVIEW",
 "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 23"}],
 "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": true, "warning_source": "电气安全红线十条.md 第3条", "action": "【强制高压 LOTO】停电（断电）→验电→放电≥15分钟→接地→挂牌上锁，残压<36V 方可开柜"}],
 "required_spares": [],
 "estimated_hours_and_level": {"estimated_hours": 1.5, "urgency_level": "P2", "assignee_skill_required": "高压电工持证"}}}
```

### 场景 C：KM1 接触器故障（备件缺件预警 + 调拨草稿）

```powershell
# C1 查接触器库存：1 台 ≤ 安全线 3 台 → is_shortage=true
curl.exe "http://127.0.0.1:18081/api/erp/v1/spare/stock?part_no=SP-CON-LC1D18&site_id=East_China"

# C2 生成跨仓调拨草稿（华南 → 华东，1 台）
curl.exe -X POST http://127.0.0.1:18081/api/erp/v1/spare/transfer_draft -H "Content-Type: application/json" -d "{\"part_no\":\"SP-CON-LC1D18\",\"from_site\":\"South_China\",\"to_site\":\"East_China\",\"quantity\":1}"
```

一键跑完整链路（预期 conf=0.8435、`spare_shortage_warning=true`、草稿号 `TR-2025-1127-001`）：

```python
# python -c "from agent_core.fault_diagnosis_service import FaultDiagnosisService as S; r=S().diagnose('接触器打火吸不上，电机发烫','EQ-PORT-CRANE-03'); print(r['confidence']['score'], r['workorder']['spare_shortage_warning'], r['erp']['draft']['draft_no'])"
```

## 五、配置开关

| 环境变量 | 默认值 | 作用 |
|---|---|---|
| `SCADA_BASE_URL` | `http://127.0.0.1:18080` | 指向真实 Scada-LTS 时改为 `http://host:8080/Scada-LTS` |
| `SCADA_USER` / `SCADA_PASSWORD` | `admin` / `admin` | 契约凭证 |
| `ERP_BASE_URL` / `EAM_BASE_URL` | `http://127.0.0.1:18081` / `:18082` | ERP/EAM 基址 |
| `ERP_SITE_ID` / `EAM_SITE_ID` | `East_China` | 站点头 |

## 六、两条业务红线

1. **LOTO 强制**：维修步骤首条必须 `is_safety_warning=true`，且覆盖停电/断电、验电、放电、接地、挂牌上锁 + `≥15 分钟`、`<36V`；命中危险词（带电插拔/带电清扫/带负荷拉闸）一票否决。
2. **置信度分流**：`C = 0.45·检索 + 0.25·图谱 + 0.20·SCADA + 0.10·安全`；`C < 0.75` 一律 `PENDING_EXPERT_REVIEW`，不自动派工；SCADA 不可用时置信度封顶 0.74。
