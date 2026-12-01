# 系统业务流程与 Agent 架构技术规格书（PRD）

| 项目 | 内容 |
|---|---|
| 文档编号 | GD01-D04 |
| 文档版本 | V1.0 |
| 产品名称 | 工业设备故障智能诊断与工单管理 Agent |
| 对标母胎 | 基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统 |
| 目标客户 | 某重工智能科技有限公司（华东/华南/西南三大基地） |
| 文档范围 | 业务流程、Agent 架构、技术组件、接口契约、数据模型、安全与非功能需求 |
| 配套交付 | 数据源盘点清册、Scada-LTS 接口契约、黑话词典、六要素 JSON Schema |

---

## 一、产品概述

### 1.1 产品定位

面向大型矿山机械、冶金装备、港口装卸设备运维场景的**企业私有知识库 + 故障诊断 Agent + 工单闭环平台**。产品不是“文档问答机器人”，而是把诊断结论直接变成可派工、可领料、可验收、可回流的**业务动作**。

### 1.2 目标

1. 故障原因定位时长从 47 分钟降到 3.2 分钟；
2. MTTR 从 6.8 小时降到 2.6 小时；
3. 一线技术员独立处置率从 34% 提升到 81%；
4. 工单平均流转周期从 4.1 天降到 1.3 天；
5. 重复性故障复发率从 28% 降到 9%；
6. 新员工独立上手周期从 6~12 个月降到约 6 周。

### 1.3 非目标

- 不做设备控制（不下发 PLC 指令、不替代 DCS/SCADA 控制回路）；
- 不做自动带电作业决策（所有高压操作必须人工执行 LOTO）；
- 不替代 EAM/ERP 主数据（只做读取、校验与工单创建）；
- 不承诺 100% 自动诊断（低置信度必须转人工）。

---

## 二、用户角色与用户故事

| 角色 | 用户故事 |
|---|---|
| 一线技术员 | 作为一线技术员，我希望用口语描述故障就能得到带依据的分步方案，以便不依赖老师傅也能处理常见故障 |
| 资深专家 | 作为专家，我希望系统先给出候选诊断与证据，我只复核疑难项，以便把时间用在真正需要判断的地方 |
| 调度主管 | 作为调度，我希望诊断结果一键转工单并按技能/负荷派工，以便减少错派和二次返修 |
| 设备部长 | 作为管理者，我希望看到 MTTR、独立处置率、复发率等指标，以便评估运维体系改进效果 |
| 安全员 | 作为安全员，我希望所有维修步骤强制包含 LOTO，以便杜绝无票/未验电作业 |

---

## 三、端到端业务流程

### 3.1 As-Is 跨角色泳道图（现状）

```mermaid
flowchart TB
    subgraph L1["一线运维技术员"]
        A1[发现设备异常] --> A2[凭经验判断]
        A2 --> A3[翻纸质手册/本地硬盘]
        A3 --> A4{能找到?}
        A4 -- 否 --> A5[电话找专家]
        A4 -- 是 --> A6[按经验处理]
        A5 --> A7[等待专家到场<br/>平均>4小时]
        A7 --> A6
        A6 --> A8[手工填写工单]
    end
    subgraph L2["资深维修专家"]
        B1[接电话] --> B2[口头指导/到场]
        B2 --> B3[凭经验诊断]
        B3 --> B4[给出处理意见]
        B4 --> B5[经验留在个人脑中]
    end
    subgraph L3["调度主管 / EAM"]
        C1[收到纸质/口头工单] --> C2[人工审核]
        C2 --> C3[凭经验派工]
        C3 --> C4[电话问库房备件]
        C4 --> C5[跨仓调拨/等待]
        C5 --> C6[工单归档]
    end
    subgraph L4["知识资产"]
        D1[纸质档案] --> D2[本地硬盘]
        D2 --> D3[异构系统]
        D3 --> D4[无法检索/无版本治理]
    end
    A5 --> B1
    A8 --> C1
    B5 -.经验流失.-> D4
    C6 -.完工即结束.-> D4
```

**As-Is 关键断点**：知识不可检索、专家不可复制、工单不可联动、经验不可沉淀。

### 3.2 To-Be 跨角色泳道图（目标）

```mermaid
flowchart TB
    subgraph L1["一线运维技术员"]
        A1[APP/PAD 多模态提报<br/>文字/语音/图片] --> A2[查看诊断报告<br/>六要素+置信度]
        A2 --> A3{置信度≥0.75?}
        A3 -- 是 --> A4[确认方案并一键转工单]
        A3 -- 否 --> A5[提交人工复核]
        A4 --> A6[按步骤维修/领料]
        A6 --> A7[完工回填]
    end
    subgraph L2["诊断 Agent"]
        B1[黑话转写/输入归一化] --> B2[混合检索<br/>Dense+BM25+RRF]
        B2 --> B3[Neo4j 图谱五元组推理]
        B3 --> B4[SCADA 实时参数校验]
        B4 --> B5[生成六要素诊断]
        B5 --> B6[LOTO/安全红线强制校验]
        B6 --> B7{安全校验通过?}
        B7 -- 否 --> B8[强制重构/拒绝出单]
        B7 -- 是 --> B9[输出结构化 JSON]
    end
    subgraph L3["资深维修专家"]
        C1[接收低置信度/疑难工单] --> C2[查看证据链]
        C2 --> C3[修正诊断/补充方案]
        C3 --> C4[二次复核完工记录]
    end
    subgraph L4["调度主管 / EAM"]
        D1[自动生成标准工单] --> D2[ERP 备件校验]
        D2 --> D3{缺件?}
        D3 -- 是 --> D4[备件缺失预警<br/>跨仓调拨草稿]
        D3 -- 否 --> D5[按技能+负荷+位置派工]
        D4 --> D5
        D5 --> D6[验收归档]
    end
    subgraph L5["数据飞轮"]
        E1[完工记录结构化] --> E2[自动脱敏]
        E2 --> E3[回流知识库/图谱]
        E3 --> E4[更新阈值/案例/工时]
        E4 --> B2
    end
    A1 --> B1
    B9 --> A2
    A5 --> C1
    C3 --> D1
    A7 --> C4
    C4 --> E1
    D6 --> E1
```

### 3.3 四大模块串联

```mermaid
flowchart LR
    M1["模块一<br/>多模态知识库底座"] --> M2["模块二<br/>混合检索+图谱增强"]
    M2 --> M3["模块三<br/>结构化诊断Agent"]
    M3 --> M4["模块四<br/>工单派工+数据飞轮"]
    M4 -.沉淀回流.-> M1
```

---

## 四、功能需求规格

### 4.1 模块一：知识库底座（FR-KB）

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-KB-01 | 支持 PDF/Word/Excel/扫描件/图片解析 | 5 类格式各 1 份样例解析成功，表格结构保留 |
| FR-KB-02 | 以设备型号/故障码/零件号为锚点分块 | 50 个案例按单案例切分，排故步骤不被截断 |
| FR-KB-03 | 元数据打标 | 每块含来源文件、章节/案例号、设备类型、故障类别、适用型号 |
| FR-KB-04 | 双索引入库 | pgvector 向量索引 + 元数据/全文索引均可检索 |
| FR-KB-05 | 版本与权限 | 文档变更留版本；按基地/角色控制可见范围 |

### 4.2 模块二：混合检索与图谱增强（FR-RET）

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-RET-01 | 黑话转写 | 词典 ≥30 组，命中后回填规范术语与候选案例 |
| FR-RET-02 | Dense + BM25 双路召回 | Top-K 各返回 ≥10 条 |
| FR-RET-03 | RRF 融合重排 | Top-3 准确率 ≥90%（教学集） |
| FR-RET-04 | SCADA 参数校验 | 调取 ≥4 类测点，返回质量位与阈值判定 |
| FR-RET-05 | 图谱五元组推理 | 现象—报警码—根因—方案—备件可关联查询 |
| FR-RET-06 | 冲突处理 | 检索证据与 SCADA 矛盾时降置信度并标注冲突 |

### 4.3 模块三：诊断 Agent（FR-DIAG）

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-DIAG-01 | 六要素输出 | 6 个字段齐全，JSON Schema 校验通过 |
| FR-DIAG-02 | 严格溯源 | 每条结论至少 1 个证据来源（文件+章节/测点+数值） |
| FR-DIAG-03 | 置信度 | 输出 0~1 置信度，并说明计算依据 |
| FR-DIAG-04 | 安全红线 | 第 1 步必须为 LOTO，缺项判定不合格 |
| FR-DIAG-05 | 低置信度转人工 | <0.75 强制进入人工审核流 |
| FR-DIAG-06 | 多语言/口语适配 | 支持车间口语、方言词、错别字归一 |

### 4.4 模块四：工单与飞轮（FR-WO）

| 编号 | 需求 | 验收标准 |
|---|---|---|
| FR-WO-01 | 诊断一键转工单 | 六要素映射为 EAM 工单字段，无需二次录入 |
| FR-WO-02 | ERP 备件校验 | 返回本地库存、安全库存、库位、跨仓库存与 ETA |
| FR-WO-03 | 缺件预警 | local_stock≤0 且 is_shortage=true 时标记预警并生成调拨草稿 |
| FR-WO-04 | 智能派工 | 按技能、负荷、位置、班次匹配，返回匹配理由 |
| FR-WO-05 | 完工回填 | 必填故障描述、实际操作步骤、处理结果、耗时、备件消耗 |
| FR-WO-06 | 数据飞轮 | 脱敏后自动生成案例候选，经专家复核入库 |

---

## 五、LangGraph 诊断 Agent 架构

### 5.1 状态机总览

```mermaid
stateDiagram-v2
    [*] --> INGEST
    INGEST --> NORMALIZE: 多模态输入
    NORMALIZE --> ROUTE_INTENT
    ROUTE_INTENT --> RETRIEVE: 故障诊断
    ROUTE_INTENT --> QUERY: 知识查询
    ROUTE_INTENT --> SAFETY: 安全咨询
    QUERY --> GENERATE_ANSWER
    GENERATE_ANSWER --> [*]
    SAFETY --> SAFETY_AUDIT
    RETRIEVE --> GRAPH_REASON
    GRAPH_REASON --> SCADA_VERIFY
    SCADA_VERIFY --> EVIDENCE_FUSE
    EVIDENCE_FUSE --> DIAGNOSE
    DIAGNOSE --> SAFETY_AUDIT
    SAFETY_AUDIT --> CONFIDENCE_GATE: 通过
    SAFETY_AUDIT --> REWORK: 不通过
    REWORK --> RETRIEVE
    CONFIDENCE_GATE --> HUMAN_REVIEW: <0.75
    CONFIDENCE_GATE --> ERP_CHECK: >=0.75
    HUMAN_REVIEW --> ERP_CHECK: 专家确认
    HUMAN_REVIEW --> REJECT: 驳回
    ERP_CHECK --> COMPOSE_WORKORDER
    COMPOSE_WORKORDER --> EAM_DISPATCH
    EAM_DISPATCH --> FEEDBACK
    FEEDBACK --> [*]
    REJECT --> [*]
```

### 5.2 节点职责

| 节点 | 职责 | 输入 | 输出 |
|---|---|---|---|
| INGEST | 接收文字/语音/图片，生成 request_id，落审计 | 多模态请求 | 原始输入 |
| NORMALIZE | 语音转写、OCR、黑话词典匹配、实体抽取 | 原始输入 | normalized_text、jargon_hits、device_id |
| ROUTE_INTENT | 意图分类：诊断/查询/安全/工单状态 | normalized_text | intent |
| RETRIEVE | Dense+BM25 双路召回、RRF 重排 | query | top_k chunks |
| GRAPH_REASON | Neo4j 五元组关联推理 | 实体+候选案例 | graph_evidence |
| SCADA_VERIFY | 调 Scada-LTS 取实时值/告警，阈值比对 | device_id、metric list | scada_snapshot、conflicts |
| EVIDENCE_FUSE | 融合文档证据、图谱证据、实时数据 | 三路证据 | evidence_sources、conflict_flag |
| DIAGNOSE | LLM 生成候选诊断与六要素草案 | evidence | diagnosis_candidates、draft |
| SAFETY_AUDIT | 校验 LOTO/红线条款/步骤顺序 | draft | passed、missing_steps |
| CONFIDENCE_GATE | 阈值路由 | confidence | auto / manual |
| HUMAN_REVIEW | 人工专家中断/修正（LangGraph interrupt） | draft+证据 | 修正后 draft |
| ERP_CHECK | 备件库存校验、缺件预警 | required_spares | 校验后备件 |
| COMPOSE_WORKORDER | 组装六要素 JSON，Schema 校验 | draft+spares | workorder_payload |
| EAM_DISPATCH | 创建工单并派工 | payload | workorder_no、assignee |
| FEEDBACK | 完工回填、脱敏、回流 | 完工记录 | 新案例候选 |

### 5.3 Agent 状态 Schema（TypedDict 摘要）

```python
class DiagnosisState(TypedDict, total=False):
    request_id: str
    session_id: str
    site_id: str
    device_id: str
    user_input: dict          # text / audio / image
    normalized_text: str
    jargon_hits: list[dict]
    intent: str
    retrieved_chunks: list[dict]
    graph_evidence: list[dict]
    scada_snapshot: list[dict]
    conflicts: list[dict]
    diagnosis_candidates: list[dict]
    confidence_score: float
    evidence_sources: list[dict]
    repair_steps_with_safety: list[dict]
    required_spares: list[dict]
    estimated_hours_and_level: dict
    safety_check: dict
    route: str                # auto / manual
    workorder_payload: dict
    workorder_no: str
    dispatch_result: dict
    feedback: dict
    audit_trail: list[dict]
    errors: list[dict]
```

### 5.4 关键路由规则

```python
def route_after_safety(state):
    if not state["safety_check"]["passed"]:
        return "rework"
    return "confidence_gate"

def route_after_confidence(state):
    return "human_review" if state["confidence_score"] < 0.75 else "erp_check"

def route_after_erp(state):
    # 缺件不阻断工单创建，但必须标记预警并生成调拨草稿
    return "compose_workorder"
```

---

## 六、技术组件与选型

| 层 | 组件 | 选型 | 职责 | 关键约束 |
|---|---|---|---|---|
| 接入层 | API 网关 | FastAPI | 鉴权、限流、路由、审计 | P95 网关开销 <50ms |
| 编排层 | Agent 编排 | LangGraph | 状态机、条件边、人工中断 | 每步可观测、可回放 |
| 模型层 | LLM | Qwen2.5-72B 私有部署 / 千问 Qwen3.5 | 诊断推理、步骤生成 | 私有网络、FP8/量化、响应 ≤8s |
| 模型层 | Embedding | text-embedding-v3 | 文档与 Query 向量化 | 维度/版本固定，变更需重建索引 |
| 解析层 | 文档解析 | MinerU | 版面分析、表格/图注/警告框抽取 | 扫描件 OCR 准确率抽检 |
| 检索层 | 向量库 | PostgreSQL + pgvector | 向量检索 + 元数据过滤 | HNSW 索引、Top-K 可调 |
| 检索层 | 关键词 | BM25（Elasticsearch/OpenSearch 或 PG 全文） | 设备编号/故障码精确匹配 | 中文分词词典含设备型号 |
| 检索层 | 融合 | RRF | 双路排名融合 | k=60 可配 |
| 图谱层 | 图数据库 | Neo4j | 五元组推理、设备层级 | 实体对齐与去重 |
| 工具层 | SCADA | Scada-LTS REST API | 实时值、告警 | Basic Auth、质量位校验 |
| 工具层 | ERP | 备件库存 API / Mock | 库存、安全线、跨仓 | 缺件规则强制 |
| 工具层 | EAM | create_and_dispatch API / Mock | 工单创建、派工 | 六要素 Schema 校验 |
| 流程层 | 工单引擎 | Camunda | 审批、派工、验收流转 | 与 EAM 双向同步 |
| 前端 | PC/移动/PAD | Vue3 + Element Plus | 提报、诊断报告、工单 | 弱网离线缓存 |
| 可观测 | 日志/追踪 | OpenTelemetry + Prometheus + Grafana | 全链路追踪、指标 | 每次诊断有 trace_id |
| 安全 | 权限 | RBAC + 基地数据隔离 | 最小权限 | 高压操作双人复核 |

---

## 七、接口规格

### 7.1 内部诊断 API

**POST /api/agent/v1/diagnose**

请求：

```json
{
  "request_id": "REQ-20261127-0001",
  "site_id": "华东",
  "device_id": "EQ-PORT-CRANE-03",
  "input": {
    "type": "text",
    "content": "3号门机主起升变频器跳红灯报04，复位后又跳，IGBT温度有点高"
  },
  "options": {"top_k": 8, "include_scada": true}
}
```

响应：

```json
{
  "request_id": "REQ-20261127-0001",
  "intent": "fault_diagnosis",
  "jargon_hits": [
    {"colloquial": "变频器跳红灯报04", "standard_term": "变频器加速运行过电流故障", "fault_code": "ERR04", "confidence": 0.95}
  ],
  "diagnosis": {
    "fault_classification": {"device_id": "EQ-PORT-CRANE-03", "fault_type": "主起升变频器过流故障", "fault_code": "ERR04", "root_cause": "逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损"},
    "confidence_score": 0.92,
    "evidence_sources": [{"source": "50个故障案例库.md", "section": "案例 21", "match_rate": 0.94}],
    "repair_steps_with_safety": [{"step_order": 1, "is_safety_warning": true, "warning_source": "电气安全红线十条.md 第3条", "action": "【强制高压 LOTO】..."}],
    "required_spares": [{"part_no": "SP-DRV-VFD-G120-5K5", "part_name": "变频器 SINAMICS G120 5.5kW", "quantity": 1, "bin_location": "A-02-01", "stock_status": "INSTOCK"}],
    "estimated_hours_and_level": {"estimated_hours": 2.5, "urgency_level": "P1", "assignee_skill_required": "高压电工持证"}
  },
  "route": "auto",
  "latency_ms": 6420,
  "trace_id": "trace-abc-123"
}
```

### 7.2 SCADA 接口

详见 [scada_api_contract.json](../02_数据源与接口/scada_api_contract.json)。

- `GET /api/point_value/getValue/{xid}`：单点实时值、时间戳、质量位；
- `GET /api/point_value/getLatestValues?xids=...`：批量快照；
- `GET /api/events/search?acknowledged=false&alarmLevel=CRITICAL`：活跃告警。

### 7.3 ERP 备件接口

**GET /api/erp/v1/spares/{part_no}?site_id=华东**

```json
{
  "part_no": "SP-INV-FUSE-01",
  "name": "快速熔断器 690V 500A",
  "local_stock": 0,
  "safety_stock": 2,
  "is_shortage": true,
  "bin_location": "A-04-12",
  "cross_warehouse": [
    {"site": "South_China", "stock": 12, "eta_days": 1.5}
  ]
}
```

**工程红线**：若 `local_stock <= 0` 且 `is_shortage == true`，Agent 必须在工单 JSON 标记“备件缺失预警”，并生成跨仓调拨申请草稿。

### 7.4 EAM 工单派发接口

**POST /api/eam/v1/workorder/create_and_dispatch**

输入必须是完整六要素 JSON；`confidence_score < 0.75` 时接口拒绝“auto”模式，只接受 `manual_review`。

响应：

```json
{
  "workorder_no": "WO-2026-1127-0001",
  "status": "ASSIGNED",
  "assigned_technician_id": "T-1003",
  "assigned_technician_name": "王工（示例）",
  "planned_start": "2026-11-27T14:00:00+08:00",
  "match_reason": "技能匹配：高压电工持证 + 变频器维修；当前负荷 1 单；距设备 0.8km"
}
```

### 7.5 接口错误模型

```json
{"code": 400, "message": "Schema validation failed: repair_steps_with_safety[0].is_safety_warning must be true", "trace_id": "trace-abc-123"}
```

---

## 八、数据模型

### 8.1 知识块元数据

| 字段 | 类型 | 说明 |
|---|---|---|
| chunk_id | string | 唯一 ID |
| doc_id | string | 来源文档 |
| source_path | string | 文件路径 |
| section | string | 章节/案例号 |
| page | string | 页码 |
| device_type | string | 电机/PLC/伺服/通讯/传感器 |
| fault_category | string | 故障类别 |
| applicable_models | array | 适用设备型号 |
| text | string | 块文本 |
| embedding | vector | 向量 |
| version | string | 文档版本 |
| acl | array | 可见基地/角色 |

### 8.2 图谱五元组

```text
(故障现象)-[HAS_CODE]->(报警代码)
(报警代码)-[ROOT_CAUSE]->(根本原因)
(根本原因)-[REPAIR_WITH]->(处理方案)
(处理方案)-[REQUIRES_PART]->(备件)
(设备)-[HAS_COMPONENT]->(部件)
```

### 8.3 工单六要素

以 [workorder_six_elements.schema.json](../02_数据源与接口/workorder_six_elements.schema.json) 为准，强制字段：

1. `fault_classification`：设备、系统、故障类型、故障码、根因；
2. `confidence_score`：0~1；
3. `evidence_sources`：至少 1 条，必须含章节或测点；
4. `repair_steps_with_safety`：至少 2 步，第 1 步必须安全警告；
5. `required_spares`：备件编码、数量、库存状态；
6. `estimated_hours_and_level`：工时、P0/P1/P2、技能要求。

---

## 九、安全红线与合规设计

### 9.1 LOTO 强制校验

```mermaid
flowchart TD
    A[生成维修步骤草案] --> B{第1步是LOTO?}
    B -- 否 --> C[判定不合格]
    B -- 是 --> D{停电/验电/放电/挂地线/挂牌上锁 五步齐全?}
    D -- 否 --> C
    D -- 是 --> E{引用了红线条款?}
    E -- 否 --> C
    E -- 是 --> F[通过]
    C --> G[强制重构/不允许出单]
```

**规则**：

1. 第 1 步必须 `is_safety_warning=true`，且 `warning_source` 指向《电气安全红线十条.md》具体条款；
2. 必须覆盖“停电→验电→放电→挂接地线→挂牌上锁”五步；
3. 高压场景必须包含“等待电容放电 15 分钟，母线电压 <36V 方可触碰”；
4. 未通过则 `route=rework`，不得进入 `erp_check`。

### 9.2 Prompt 注入与幻觉防护

- 系统 Prompt 固定“只依据检索证据回答，无证据则声明不足”；
- 对用户输入做指令注入检测，隔离文档中的恶意指令；
- 输出必须带 `evidence_sources`，无来源结论直接丢弃；
- 关键参数（阈值、备件号、故障码）用规则引擎二次校验，不只依赖 LLM。

### 9.3 数据安全

- 基地数据隔离：华东/华南/西南按 ACL 过滤；
- 个人信息脱敏：姓名、电话、工号在回流前脱敏；
- 审计：每次诊断记录输入、检索证据、输出、人工修改、派工结果；
- 权限：高压操作工单需“高压电工持证”且双人复核。

---

## 十、非功能需求

| 类别 | 指标 | 目标 |
|---|---|---|
| 性能 | 诊断 API P95 延迟 | ≤8 秒（含检索与 SCADA） |
| 性能 | 检索 P95 | ≤800ms |
| 性能 | 并发 | ≥50 并发诊断请求 |
| 可用性 | 服务可用性 | ≥99.5% |
| 可靠性 | 故障恢复 | RTO ≤2h，RPO ≤15min |
| 准确性 | Top-3 检索准确率 | ≥91.7% |
| 准确性 | 六要素 Schema 通过率 | 100%（不合格不得出单） |
| 安全 | 高风险工单人工复核率 | 100% |
| 可观测 | 全链路追踪 | 每次诊断有 trace_id |
| 兼容 | 终端 | PC/移动 APP/PAD，弱网可缓存 |

---

## 十一、实施路径与里程碑

| 阶段 | 周期 | 核心任务 | 退出标准 |
|---|---|---|---|
| 一期：知识入库 | 第 1~8 周 | 文档解析流水线、12,000 份文档入库、pgvector 部署 | 17 篇教学文档 + 抽样 500 份真实文档可检索 |
| 二期：诊断上线 | 第 9~18 周 | LLM 私有化、RAG 链路、移动端、单基地试点 | Top-3 ≥90%，P95 ≤8s，试点基地可用 |
| 三期：工单闭环 | 第 19~28 周 | EAM 改造、智能派工、知识回流、三基地推广 | 工单自动生成率 ≥80%，MTTR 下降 ≥50% |

---

## 十二、验收标准映射

| 工单验收红线 | 本规格书对应章节 | 交付物 |
|---|---|---|
| 端到端 As-Is/To-Be 跨角色泳道图 | 3.1 / 3.2 | 本文件 + `流程图/as_is_swimlane.mmd`、`to_be_swimlane.mmd` |
| LangGraph 状态机技术架构图 | 5.1 / 5.2 | 本文件 + `流程图/langgraph_state_machine.mmd` |
| 严格溯源六要素 JSON Schema | 8.3 | `workorder_six_elements.schema.json` |
| 3 类角色与 4 大痛点 | 二、三章 | `01_业务解构与ROI` |
| 6 大 ROI 指标 | 1.2、ROI 报告 6.1 | `01_业务解构与ROI` |
| 8 目录 17+ 文件建档 | 数据源清册 | `工业数据源盘点清册.xlsx/.json` |
| SCADA 可执行验证用例 | 7.2 | `scada_lts_client.py`、`curl_examples.sh` |
| ERP/EAM Mock | 7.3 / 7.4 | `erp_spare_mock.json`、`eam_workorder_mock.json` |
| ≥30 组黑话映射 | 4.2 FR-RET-01 | `工业黑话与规范术语映射词典V1.0.json` |

---

## 十三、风险与假设

| 风险 | 影响 | 缓解 |
|---|---|---|
| 文档质量差/扫描件模糊 | 检索准确率下降 | 人工审核流水线、关键文档二次标注 |
| SCADA 测点缺失/质量位异常 | 交叉校验失效 | 质量位为 BAD 时降置信度并提示人工确认 |
| LLM 幻觉 | 错误维修步骤 | 严格溯源 + 规则校验 + 低置信度转人工 |
| 一线不使用 | ROI 无法兑现 | PAD/APP 适配现场、培训、试点激励 |
| EAM/ERP 接口不稳定 | 工单无法闭环 | 幂等重试、Mock 兜底、异步补偿 |
| 安全红线被绕过 | 人身/设备事故 | 服务端强制校验，不依赖前端；审计追责 |

---

## 附录 A：业务能力思维导图

```mermaid
mindmap
  root((工业设备故障智能诊断与工单管理Agent))
    业务目标
      定位47min→3.2min
      MTTR6.8h→2.6h
      独立处置率34%→81%
      工单周期4.1d→1.3d
      复发率28%→9%
      新员工6-12月→6周
    用户角色
      一线技术员
      资深专家
      调度主管/EAM
    四大模块
      多模态知识库底座
      混合检索与图谱增强
      结构化诊断Agent
      工单派发与数据飞轮
    技术组件
      MinerU
      text-embedding-v3
      pgvector
      Neo4j
      Qwen2.5-72B
      LangGraph
      Scada-LTS
      ERP/EAM
    安全红线
      LOTO五步
      两票三制
      低置信度转人工
```

## 附录 B：接口文档索引

| 接口 | 方法 | 路径 | 文档 |
|---|---|---|---|
| 单点实时值 | GET | /api/point_value/getValue/{xid} | `scada_api_contract.json` |
| 批量实时值 | GET | /api/point_value/getLatestValues | `scada_api_contract.json` |
| 活跃告警 | GET | /api/events/search | `scada_api_contract.json` |
| 诊断 | POST | /api/agent/v1/diagnose | 本文件 7.1 |
| ERP 备件 | GET | /api/erp/v1/spares/{part_no} | 本文件 7.3 |
| EAM 派工 | POST | /api/eam/v1/workorder/create_and_dispatch | 本文件 7.4 |
