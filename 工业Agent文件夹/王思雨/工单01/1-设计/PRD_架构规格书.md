# 工业设备故障智能诊断与工单管理 Agent · PRD 与架构规格书

> 工单01 交付物：母胎产品解构 + 资产盘点 + 业务泳道图 + LangGraph 诊断 Agent 架构图 + 接口契约 + 安全红线。
> 配套：`docs/MODEL_PROMPT_MATRIX.md`（模型/Prompt 矩阵）、`configs/retrieval/black_slang_map.yaml`（黑话映射）。

## 1. 母胎产品全景解构

工业现场母胎产品（港口门机 / 产线电气设备）故障诊断与维修的全链路，拆解为 **4 大模块、8 个角色、3 类数据**：

| 模块 | 核心活动 | 关键角色 | 痛点 |
|---|---|---|---|
| ① 故障感知与上报 | 现场报警、SCADA 取数、技师口述/拍照/扫码 | 现场技师、班组长 | 描述黑话化、信息缺失、误报漏报 |
| ② 智能诊断与检索 | 故障码解析、根因推理、备件匹配、安全步骤生成 | 诊断 Agent、维修专家 | 纯向量语义漂移、表格切碎、缺乏动态动作 |
| ③ 工单与派工 | 工单生成、EAM 派工、ERP 备件校验、状态流转 | 调度员、ERP/EAM 系统 | 手工录单慢、备件错配、派工无依据 |
| ④ 维修执行与知识沉淀 | LOTO 执行、结果回填、专家审核、归档入案例库 | 维修技师、专家审核员 | 经验流失、无数据飞轮 |

**算清业务账（6 个 ROI 指标）**：平均故障修复时长 MTTR ↓35%、备件一次齐套率 ↑40%、非计划停机台时 ↓30%、专家重复答疑工时 ↓60%、工单一次派工准确率 ↑、知识复用率 ↑。

## 2. 端到端跨角色业务重构泳道图（Mermaid）

```mermaid
flowchart LR
    subgraph 现场["现场层"]
        A[现场技师<br/>报警/口述/扫码] --> B[SCADA 系统<br/>实时取数]
    end
    subgraph 智能体["诊断 Agent 层"]
        C[意图识别] --> D[混合检索+图谱]
        D --> E[6要素诊断+LOTO]
        E --> F{置信度门<br/>≥0.75 且非高风险?}
        F -->|是| G[生成工单草稿]
        F -->|否| H[转专家审核]
    end
    subgraph 业务["业务系统层"]
        I[ERP 备件库存] --> G
        J[EAM 派工] --> G
        G --> K[工单状态机流转]
    end
    subgraph 执行["执行与沉淀层"]
        K --> L[维修技师 LOTO 执行]
        L --> M[结果回填]
        M --> N[专家审核]
        N -->|归档| O[知识案例库沉淀<br/>数据飞轮]
        O -.反哺.-> D
    end
    A --> C
    B --> E
    H --> N
```

## 3. LangGraph 诊断 Agent 架构技术规格图（Mermaid）

```mermaid
flowchart TD
    Q[用户 Query] --> CI{classify_intent<br/>意图识别}
    CI -->|diagnose| RT[retrieve<br/>混合检索]
    CI -->|spare| QE[query_erp]
    CI -->|greeting| END[end]
    subgraph RET["检索子图（5 步）"]
        RT --> RW[retrieve.rewrite<br/>黑话改写+注入剥离]
        RW --> DN[retrieve.dense<br/>BGE 向量]
        RW --> BM[retrieve.bm25<br/>关键词+故障码加权]
        DN --> FU[retrieve.fusion<br/>RRF 融合]
        BM --> FU
        FU --> RR[retrieve.rerank<br/>bge-reranker-large 重排]
        RR --> GP[retrieve.graph<br/>知识图谱增强]
    end
    GP --> SC[fetch_scada<br/>SCADA 实时/历史取数]
    SC --> DG[diagnose<br/>LLM 6要素诊断]
    subgraph DIA["诊断子图（4 步）"]
        DG --> LG[diagnose.llm_generate]
        LG --> SV[diagnose.schema_validate<br/>JSON Schema 校验+自愈≤3]
        SV --> LO[diagnose.loto_enforce<br/>LOTO 一票否决]
        LO --> CG[diagnose.confidence_gate<br/>≥0.75 且非高风险]
    end
    CG -->|needs_human| END2[end]
    CG -->|通过| QE2[query_erp<br/>备件库存校验]
    QE2 --> WO[generate_workorder<br/>生成工单]
    WO --> DM[dispatch_eam<br/>EAM 派工]
    DM --> MS[memory_sediment<br/>三层记忆沉淀]
    MS --> END3[end]
    END --> END3
    END2 --> END3
```

**节点数**：19（含 5 个检索子步 + 4 个诊断子步）。**状态**：trace 字段 `Annotated[list, reducer]` 追加，全链路可观测。

## 4. 数据模型 ER 图（Mermaid）

```mermaid
erDiagram
    WORK_ORDER ||--o{ WORKORDER_EVENT : has
    WORK_ORDER ||--o{ SPARE_LINE : contains
    WORK_ORDER }o--|| DIAGNOSIS : from
    DIAGNOSIS ||--o{ EVIDENCE : cites
    DIAGNOSIS ||--o{ TRACE_NODE : produces
    WORK_ORDER {
        string workorder_id PK
        string title
        string status
        string priority
        string area
        string root_cause
        string risk_level
        datetime created_at
    }
    SPARE_LINE {
        string part_no
        int stock
        string warehouse
    }
    KNOWLEDGE_CASE {
        string case_id PK
        string workorder_id FK
        string actual_root_cause
        string actual_measure
        string outcome
    }
    TRACE {
        string session_id PK
        string query
        float confidence
        bool needs_human
    }
```

**存储位置**：工单/事件 → docstore `workorders`；知识沉淀 → docstore `knowledge_cases`（数据飞轮）；情景记忆 → `traces`；语义记忆 → `semantic_memory`；缓存 → KV `semcache:entries`。

## 5. 端到端诊断时序图（Mermaid）

```mermaid
sequenceDiagram
    participant U as 现场技师
    participant A as 诊断Agent
    participant R as 混合检索+图谱
    participant S as SCADA
    participant L as LLM(DeepSeek-Flash)
    participant E as ERP
    participant M as EAM
    participant K as 知识库
    U->>A: 报ERR04跳闸
    A->>A: classify_intent (diagnose)
    A->>R: retrieve (改写→dense+bm25→RRF→rerank→图谱)
    R-->>A: top-3 证据 + 图谱根因
    A->>S: fetch_scada (母线电压/IGBT温度)
    S-->>A: 实时读数
    A->>L: diagnose 6要素 (自愈重试≤3)
    L-->>A: 诊断+LOTO+置信度
    A->>A: 置信度门 (≥0.75 且非高风险 → 通过)
    A->>E: query_erp (FF450R12KE4 库存)
    E-->>A: 华东库区 12 件
    A->>A: generate_workorder
    A->>M: dispatch_eam (华东张工)
    M-->>A: 派工成功
    A->>K: memory_sediment (语义+情景)
    A-->>U: 诊断结论+工单+派工+安全步骤
```

## 6. 资产盘点（8 大目录 / 17+ 文档）

知识库原始语料位于 `data/raw/`，构建产物位于 `data/kb/`（1262 向量 / 1024 维 / 19 文件 / 图谱 90 节点 86 关系）：

| 目录 | 内容 |
|---|---|
| 故障库 | 50 个工厂常见电气故障案例 + 汇川变频器故障案例库（ERR04 等） |
| 点检标准 | 日/周点检表（被切碎的表格，工单02 缺陷二） |
| 备件管理 | 备件安全库存表（27 项）+ 变频器功率模块清单 |
| 台账与票样 | 设备台账、作业票/操作票票样、MTTR/MTBF 统计 |
| 制度文件 | 电气设备管理制度汇编 |
| 应急演练 | 电气设备应急预案、演练复盘报告样例 |
| 图纸与手册 | （SCADA 点表 / 设备图纸索引） |
| 工单样例 | 历史工单样例（供 golden 与 few-shot） |

**Golden Test Set**：`data/golden/golden_test_set.jsonl`，117 条（exact_code 47 / multi_param 36 / high_risk 34，分布 40/31/29 ✓ ≥100）。

## 7. LOTO 安全红线（一票否决）

任何诊断结论的处置步骤必须以 **停电→验电→放电→挂接地线→挂牌上锁（LOTO）** 为首步；LLM 生成的步骤若首步非 LOTO，由 `diagnose.loto_enforce` 节点强制重写置顶，并在 trace 标记 `loto_ok`。高风险作业（高压/带电/动火）强制 `needs_human=True` 转专家审核，**绝不自动派工**。

## 8. 接口契约探查

| 系统 | 契约 | 实现 |
|---|---|---|
| SCADA-LTS | REST：`/api/realtime/{device}`、`/api/history/{code}` | `agent/tools/scada.py`：real HTTP，超时降级 mock（确定性读数支撑 ERR04 复现） |
| ERP | REST：`/api/spare/{part_no}?warehouse=` | `agent/tools/erp.py`：real HTTP，失败降级 mock（FF450R12KE4 华东库存 12） |
| EAM | REST：`/api/workorder/dispatch` | `agent/tools/eam.py`：按区域派工（华东→张工 E-EAST-001） |

## 9. 交付清单（工单01）

- [x] 母胎产品 4 模块解构与 6 个 ROI 指标
- [x] 业务泳道图（§2）+ LangGraph Agent 架构图（§3）+ ER 图（§4）+ 时序图（§5）
- [x] 8 大目录资产盘点（§6）
- [x] LOTO 安全红线（§7）
- [x] SCADA / ERP / EAM 接口契约（§8）
- [x] 黑话映射 `configs/retrieval/black_slang_map.yaml`
- [x] 模型/Prompt 矩阵 → `docs/MODEL_PROMPT_MATRIX.md`
