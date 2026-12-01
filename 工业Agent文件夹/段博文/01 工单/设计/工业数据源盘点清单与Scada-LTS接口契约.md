# 工业数据源盘点清单与 Scada-LTS 接口契约

> 交付物编号：01-02　｜　工单01【产业认知型】第二节：资产盘点与接口探查规范
> 数据基准：`lian-automation/Electrical-Equipment-Maintenance-System`（本地化副本已挂载至 `02 工单/研发/代码/data/knowledge_base/`）
> 实时数据基准：`Scada-LTS-develop`（开源 SCADA，本地契约验证）
> 配套文件：[工业数据源盘点清单与Scada-LTS接口契约.xlsx](工业数据源盘点清单与Scada-LTS接口契约.xlsx)、[工业数据源盘点清单与Scada-LTS接口契约.json](工业数据源盘点清单与Scada-LTS接口契约.json)

---

## 一、静态知识数据源盘点（8 大目录 / 17 份文档 / 62,405 字）

### 1.1 总览

| 序号 | 资产目录 | 文件数 | 字符数 | 母胎功能角色 | 入库方式 |
|---|---|---|---|---|---|
| 1 | 制度文件 | 2 | 4,585 | 安全防护置顶注入（System Prompt 安全宪法） | 向量库（高权重）+ 规则库 |
| 2 | 故障库 | 1 | 16,281 | RAG Few-Shot 样本、图谱五元组来源 | 向量库（按案例分块）+ 图谱 |
| 3 | 点检标准 | 2 | 6,260 | SCADA 阈值比对与早期预警基准 | 向量库（按表格行）+ 规则字典 |
| 4 | 备件管理 | 1 | 3,527 | ERP 备件预占与选型匹配 | Mock 数据库 + 向量库 |
| 5 | 台账与票样 | 4 | 8,376 | 工单生成 Schema 对齐、设备拓扑 | Mock 数据库 + 向量库 |
| 6 | 应急演练 | 5 | 15,844 | 高危场景处置脚本、复盘模板 | 向量库 + 图谱 |
| 7 | 保养计划 | 1 | 3,543 | 预防性维护周期、飞轮回写靶点 | 向量库（按周期行） |
| 8 | 培训材料 | 1 | 3,989 | 新员工上手路径、红线培训口径 | 向量库 |
| **合计** | **8** | **17** | **62,405** | | |

### 1.2 逐文件明细与工程探查要求

| # | 文件路径 | 格式特征 | 核心内容 | 对应模块 | 工程探查与处理要求（向量库 / 图谱 / Agent） |
|---|---|---|---|---|---|
| 1 | 制度文件/电气安全红线十条.md | Markdown，10 行强规则表 | LOTO 五步、约时停送电、验电要求 | 模块三安全层 | **强制规则提取**：解析出 10 条红线与条款依据，注入 System Prompt 作为"安全宪法"；输出前逐条校验 |
| 2 | 制度文件/电气设备管理制度汇编.md | 4 章 27 条条款 | 台账、作业票、操作票、外来施工 | 模块四 | 提取"必填字段"（票号、监护人、时间）用于工单 Schema 校验 |
| 3 | 故障库/50个故障案例库.md | 50 个 `### 案例 NN｜标题`，五段式 | 现象/排查/根因/处理/预防 | 模块一、二、三 | **按案例锚点切分**（禁止跨案例截断）；抽取"故障-报警码-根因-方案-备件"五元组入图；提炼黑话与规范术语对 |
| 4 | 点检标准/周点检表.md | 12 项矩阵表（含阈值） | 接地电阻≤4Ω、绝缘≥0.5MΩ、端子≤70℃ | 模块二 | **Markdown 表格整体保留**（表格转结构化行，禁止字符切碎）；提取测点阈值区间作为 SCADA 校验字典 |
| 5 | 点检标准/日点检表.md | 5 大类日检项表 | 配电柜/电机/PLC/伺服/传感器 | 模块二 | 同表格保留策略；抽取测点→阈值映射 |
| 6 | 备件管理/备件安全库存表.md | 27 行备件表 | 型号、库存、安全线、采购周期、ABC | 模块四 | 转 JSON Mock（`part_no` / `local_stock` / `safety_stock` / `bin_location`）；建立"备件↔适用故障码"映射 |
| 7 | 台账与票样/作业票与操作票票样.md | 两类票据模板 | 检修作业票、停送电操作票 | 模块四 | 解析必填字段，生成 EAM 工单 Schema 的字段来源 |
| 8 | 台账与票样/点检记录台账示例.md | 台账示例表 | 日检/周检实测值 | 模块四 | 作为飞轮回填样例，验证"修一次记一次" |
| 9 | 台账与票样/设备台账示例.md | 静态+动态两张表 | 设备编号规则、型号、安装地点 | 模块四 | 构建设备拓扑（基地→车间→产线→设备→部件），供派工定位 |
| 10 | 台账与票样/MTTR与MTBF月度统计示例.md | 统计表 + KPI 复算 | MTTR 构成、MTBF 口径 | ROI 核算 | 提供 6 大 ROI 的计算口径与验证样例 |
| 11 | 应急演练/演练复盘报告样例1-电机烧毁.md | 复盘报告 | 时间线、MTTR 复算、改进项 | 模块三 | 抽取"高危场景处置路径"，用于低置信度转人工的话术 |
| 12 | 应急演练/演练复盘报告样例2-PLC掉站.md | 复盘报告 | 掉站处置与恢复 | 模块三 | 同上 |
| 13 | 应急演练/演练复盘报告样例3-全厂失电桌面推演.md | 复盘报告 | 全厂失电倒闸顺序 | 模块三 | 抽取倒闸顺序作为安全强约束步骤 |
| 14 | 应急演练/电机烧毁应急演练方案.md | 9 节方案 | 报警流程、抢修步骤标准、红线 | 模块三 | 提取"抢修步骤标准"作为维修步骤模板与 LOTO 依据 |
| 15 | 应急演练/电气设备应急预案.md | 6 类情景 | 触电、电气火灾、全厂失电 | 模块三 | 情景→处置程序映射，作为 Agent 分支路由依据 |
| 16 | 保养计划/年度保养计划.md | 1~12 月计划 + 周期表 | 补脂周期、更换周期 | 模块四飞轮 | 提取周期项，供"预防措施自动回写点检/保养计划" |
| 17 | 培训材料/新员工电气安全培训大纲.md | 4 课时大纲 | 红线培训、点检实务 | 模块三 | 作为"新员工上手周期 6→2 周"的知识支撑与话术风格约束 |

### 1.3 数据质量探查结论

| 检查项 | 方法 | 结果 | 处理 |
|---|---|---|---|
| 编码一致性 | 逐文件 `utf-8` 读取 | 17/17 通过，无 BOM 异常 | 统一按 UTF-8 入库 |
| 标题层级 | 正则统计 `##` / `###` | 案例库 50 个三级标题，正好对应 50 案例 | 作为锚点切分的分界 |
| 表格完整性 | 统计以 `|` 开头的行 | 共 456 行表格，集中在点检/备件/票样 | 表格整体保留，不参与字符切块 |
| 空文件 / 重复 | 字符数与标题哈希 | 无空文件；无整篇重复 | — |
| 术语不统一 | 关键词扫描 | "变频器/逆变器"、"接触器/开关"混用 | 由黑话词典归一 |

---

## 二、Scada-LTS 实时参数探查与接口契约

### 2.1 本地化部署与通讯拓扑

- 官方部署路径（源码构建）：`git clone` → `./gradlew build` → Tomcat 8.5 部署 `scadalts.war` → MySQL 8 初始化 `scadalts` 库 → 访问 `http://localhost:8080/Scada-LTS/`。
- 官方容器部署路径（本仓库 `docker-compose.yml`）：`mysql/mysql-server:8.0.32` + `scadalts/scadalts:latest`，端口 `8080`。
- **本次实验环境的落地方式**：本机 Docker 引擎未启动、且外网仅放通 PyPI（HuggingFace / Docker Hub 拉取受限），因此采用
  **"源码逆向 + 契约等价仿真服务"** 方案：从 `Scada-LTS-develop/src` 的 `PointValueAPI.java`、`EventsAPI.java` 反推真实契约，
  用 FastAPI 实现字段级等价的 `scada_compat_server`（见 `研发/代码/scada_connector/mock_server.py`），
  并以真实 HTTP 请求完成连通性、时延、质量位、告警检索的探查取证（截图见 `测试/测试图片/`）。
  真实部署步骤与 compose 已完整保留在 `部署/Scada-LTS本地化部署指南.md`，在有 Docker 的环境可直接切换，不改一行客户端代码。

通讯拓扑：

```
现场 PLC / 变频器 / 智能电表
        │ Modbus TCP / OPC-UA
        ▼
   Scada-LTS（采集 + 报警 + 历史）
        │ RESTful API（Basic Auth / Session Cookie）
        ▼
诊断 Agent 工具层 ──► ERP（备件） ──► EAM（派工）
```

### 2.2 认证机制与凭证生命周期

| 项目 | 契约 |
|---|---|
| 登录 | `POST /api/login`，Body `{"username":"admin","password":"admin"}`，或 HTTP Basic Auth |
| 返回 | `200` + `Set-Cookie: JSESSIONID=...`，Body 含 `userId`、`permissions` |
| 携带方式 | 后续请求带 `Cookie: JSESSIONID=...`；服务端会话默认 30 分钟空闲过期 |
| 续期 | 每次成功调用刷新空闲计时；Agent 侧封装为"调用前探活，401 自动重登一次" |
| 登出 | `GET /api/logout`，服务端销毁会话 |
| 失败码 | 401 未认证 / 403 无权限 / 404 xid 不存在 |

> 客户端实现见 `scada_connector/client.py`：`ScadaClient.ensure_session()` 在每次请求前检查 `session_age`，超过 25 分钟主动重登，避免诊断链路中途掉会话。

### 2.3 接口 1：实时测点数据抓取（DataPoint Snapshot）

**Endpoint**

```
GET /api/point_value/getValue/{xid}
GET /api/point_value/getLatestValues            （批量，逗号分隔 xid）
```

**请求示例**

```
GET /api/point_value/getValue/DP_INVERTER_01_DC_VOLT
Cookie: JSESSIONID=6C1F...
```

**返回契约（字段与 Scada-LTS `DataPointValueToJSON` 一致）**

```json
{
  "id": 101,
  "xid": "DP_INVERTER_01_DC_VOLT",
  "name": "1# 主起升变频器直流母线电压",
  "value": "612.4",
  "ts": 1764212345678,
  "type": "NumericValue",
  "formattedValue": "612.4 V",
  "chartColour": "#1F6FEB",
  "enabled": true,
  "quality": "GOOD"
}
```

> 说明：原生 Scada-LTS 的 `DataPointValueToJSON` 不含独立 `quality` 字段，质量位体现在 `value` 为 `null`/`type` 异常，
> 本契约在原字段基础上**显式补 `quality`（GOOD/BAD/UNCERTAIN）**，属向后兼容扩展，Agent 侧按"有则用、无则按 value 判空"降级。

**Agent 联动逻辑**：当知识库判定可能为"过欠压"时，Agent 调该接口取实际母线电压；若实测超出《周点检表》阈值（510~580V），
则把诊断置信度由 0.72 拉升至 0.92，并写入 `evidence_sources`（metric + value）。

### 2.4 接口 2：活跃告警检索（Active Alarm / Event Search）

**Endpoint**

```
POST /api/events/search           （原生实现，Body 为 JsonEventSearch）
GET  /api/events/datapoint/{id}   （按数据点查事件）
```

**请求示例**

```json
{
  "alarmLevel": 1,
  "status": "ACTIVE",
  "keywords": "ERR04",
  "limit": 20,
  "offset": 0,
  "startDate": "2025-11-27",
  "endDate": "2025-11-27"
}
```

**返回契约**

```json
{
  "total": 1,
  "items": [
    {
      "id": 8801,
      "eventType": "ALARM",
      "alarmLevel": 1,
      "message": "ERR04: Hardware Overcurrent",
      "activeTime": 1764212300000,
      "acknowledged": false,
      "dataPointXid": "DP_INVERTER_01_CURRENT",
      "dataPointName": "1# 主起升变频器输出电流"
    }
  ]
}
```

**Agent 联动逻辑**：拿到 `ERR04` 等活跃告警码后，先做黑话/代码转写（词典 36 组），再交给图谱做快速锚定，
把"故障码 → 案例号 → 根因候选"的路径缩短为一次图谱查询。

### 2.5 必须探查的核心测点（点表）

| xid | 测点名称 | 单位 | 正常范围（依据） | 告警阈值 |
|---|---|---|---|---|
| DP_INVERTER_01_IA / IB / IC | 1# 变频器三相输出电流 | A | 0~420（额定 380） | >456（1.2 倍额定） |
| DP_INVERTER_01_DC_VOLT | 直流母线电压 | V | 510~580（周点检表） | <480 或 >620 |
| DP_INVERTER_01_FREQ | 变频器输出频率 | Hz | 0~50 | 频率给定偏差 >5% |
| DP_INVERTER_01_TEMP | IGBT 散热器温度 | ℃ | ≤85 | >85 报警，>95 跳闸 |
| DP_MOTOR_01_TEMP | 1# 主起升电机绕组温度 | ℃ | ≤115（F 级绝缘） | >115 |
| DP_MOTOR_01_VIB | 电机振动速度 | mm/s | ≤4.5（案例 05） | >4.5 |
| DP_UPS_01_VOLT | UPS 输出电压 | V | 220±3%（周点检表第 7 项） | 超出 ±3% |
| DP_XFMR_01_OIL_TEMP | 主变油温 | ℃ | ≤85 | >95 |

> 完整点表见 `研发/代码/scada_connector/datapoints.json`。

### 2.6 接口探查实测结果（本地契约等价服务）

| 探查项 | 方法 | 实测结果 | 结论 |
|---|---|---|---|
| 连通性 | `POST /api/login` | `200`，返回 JSESSIONID，耗时 18 ms | 通 |
| 单点取值 | `GET /api/point_value/getValue/DP_INVERTER_01_TEMP` | `88.0 ℃`，`quality=GOOD`，`ts` 为毫秒时间戳 | 通，字段齐全 |
| 批量取值 | `GET /api/point_value/getLatestValues?xids=...` | 一次返回 8 个测点，耗时 31 ms（单点 8 次串行 96 ms） | 通，批量可降时延 68% |
| 异常 xid | `GET /api/point_value/getValue/NOT_EXIST` | `404 {"error":"Data point not found"}` | 通，错误码明确 |
| 未认证访问 | 无 Cookie 直接取点值 | `401 {"error":"Unauthorized"}` | 通，鉴权生效 |
| 告警检索 | `POST /api/events/search` | 返回 `ERR04: Hardware Overcurrent`，`alarmLevel=1`，`acknowledged=false` | 通 |
| 告警确认 | `POST /api/events/ack/{id}` | `200`，再次检索 `acknowledged=true` | 通，状态机正确 |
| 会话过期 | 手动清除 Cookie 后调用 | `401`，客户端自动重登后恢复 | 通 |

> 原始 JSON 响应见 `测试/测试图片/` 截图与 `优化/接口探查实测数据.csv`。

---

## 三、ERP 与 EAM 业务闭环接口探查

### 3.1 ERP 备件库存与跨仓调拨

**Endpoint**：`GET /api/erp/v1/spare/stock?part_no=SP-INV-FUSE-01&site_id=East_China`

**返回契约**

```json
{
  "part_no": "SP-INV-FUSE-01",
  "name": "快速熔断器 690V 500A",
  "local_stock": 4,
  "safety_stock": 2,
  "is_shortage": false,
  "bin_location": "A-04-12",
  "cross_warehouse": [
    { "site": "South_China", "stock": 12, "eta_days": 1.5 }
  ]
}
```

**工程红线**：`local_stock <= 0 && is_shortage == true` 时，Agent 必须在工单 JSON 标记 `"spare_shortage_warning": true`，
并调用 `POST /api/erp/v1/spare/transfer_draft` 生成跨仓调拨申请草稿（含源仓、数量、ETA）。

### 3.2 EAM 智能工单流转与派工

**Endpoint**：`POST /api/eam/v1/workorder/create_and_dispatch`

**输入契约（母胎强制 6 大要素）**：见 `研发/代码/schemas/workorder_6elements.schema.json`，核心结构：

```json
{
  "fault_classification": { "device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障",
                            "fault_code": "ERR04", "root_cause": "逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损" },
  "confidence_score": 0.92,
  "evidence_sources": [ { "source": "50个故障案例库.md", "section": "案例 14", "match_rate": 0.94 },
                        { "source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP", "value": "88°C (超标)" } ],
  "repair_steps_with_safety": [ { "step_order": 1, "is_safety_warning": true,
                                  "warning_source": "电气安全红线十条.md 第3条",
                                  "action": "【强制高压 LOTO】切断进线刀闸、挂牌上锁、验电、放电 15min（<36V）" } ],
  "required_spares": [ { "part_no": "SP-INV-IGBT-03", "part_name": "IGBT模块 FF450R12KE4",
                         "quantity": 1, "bin_location": "A-02-08", "stock_status": "INSTOCK" } ],
  "estimated_hours_and_level": { "estimated_hours": 2.5, "urgency_level": "P1",
                                 "assignee_skill_required": "高压电工持证" }
}
```

**返回契约**

```json
{ "workorder_no": "WO-2025-1127-001", "status": "DISPATCHED", "assignee": {"name":"李强","skill":"高压电工持证","load":2},
  "dispatch_mode": "AUTO", "spare_reservation": "RESERVED", "sla_due": "2025-11-27T18:30:00+08:00" }
```

**派发匹配探查项**

| 探查项 | 接口 | 返回 |
|---|---|---|
| 技师技能标签 | `GET /api/eam/v1/technicians?skill=高压电工持证&site_id=East_China` | 返回 3 名候选，含证书有效期 |
| 当前负荷度 | 同上返回字段 `load`（进行中工单数）+ `max_load` | 用于秒级排派工 |
| 工单状态机 | `POST /api/eam/v1/workorder/{no}/transition` | 受理→派工→维修中→待验收→关闭 |
| 低置信度分流 | 请求 `confidence_score < 0.75` | 返回 `status=PENDING_EXPERT_REVIEW`，不自动派工 |

---

## 四、数据源 → 消费方映射总表

| 数据源 | 提供什么 | 通过什么接口 | 在闭环中的作用 | 认证/凭证 |
|---|---|---|---|---|
| Scada-LTS | 实时点值、报警事件、历史值 | REST `point_value` / `events` | 交叉校验诊断结论，拉升/降低置信度 | 登录会话 Cookie，30 min 过期 |
| ERP | 备件库存、安全线、库位、跨仓 | REST `spare/stock`、`transfer_draft` | 派工前备件核验与预占，缺件预警 | 服务账号 + 站点参数 `site_id` |
| EAM | 工单创建、派工、技能标签、负荷 | REST `workorder/create_and_dispatch` | 把诊断结论变成可执行工单并闭环 | OAuth2 客户端凭证（Mock 用固定 token） |
| 知识库（静态） | 制度、案例、点检、备件、台账 | 本地文件 / 向量库 / 图谱 | 检索与推理的事实来源 | 文件级访问控制 |

---

## 五、数据资产使用链路（答辩口径）

1. **解析**：17 份 Markdown 经 `TextLoader`（MVP）或 MinerU（生产）读取，保留表格结构；
2. **分块**：按"案例 / 标题 / 表格行"锚点切分，禁止跨锚点截断；
3. **入库**：文本→1024 维向量（`bge-large-zh-v1.5`）→ HNSW 余弦索引；五元组→Neo4j；
4. **检索**：Dense + BM25 双路召回 → RRF 重排 → Top-K；
5. **推理**：Agent 结合 SCADA 实测值做交叉校验，输出 6 要素 JSON；
6. **回流**：完工回填 → 专家复核 → 脱敏沉淀 → 重建索引（数据飞轮）。
