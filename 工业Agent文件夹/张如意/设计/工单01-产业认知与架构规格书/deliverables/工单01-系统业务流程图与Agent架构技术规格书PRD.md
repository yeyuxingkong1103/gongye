# 系统业务流程图与 Agent 架构技术规格书（PRD）

> 工单01 · 交付物 4/4 ｜ 版本 V1.0 ｜ 数据口径：教学库 REAL_KB；母胎设定 MOCK
> 适用范围：基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统（母胎产品对标）

## 1. 目标与范围

将传统“人工查手册 → 电话找专家 → 手工填工单”重构为四大模块端到端闭环：
**多模态知识库底座 → 混合检索+图谱 → 结构化诊断 Agent → 工单派工+数据飞轮**。

- 用户：一线运维技术员（1,400+）、资深维修专家、运维调度主管/EAM 工单管理员。
- 输入：文字/语音/拍照；故障码、元器件代号、工业黑话、设备编号。
- 输出：六要素结构化诊断 JSON → ERP 备件核验 → EAM 工单 + 派工 + 状态追踪 → 回填沉淀。
- 硬约束：任何维修步骤首步必须 LOTO；低置信度 < 0.75 转人工；未授权不得扣库存/派工；
  未经专家审核不得入正式知识库。

## 2. As-Is / To-Be 跨角色业务泳道图（Mermaid）

### 2.1 To-Be 端到端泳道

```mermaid
flowchart LR
  subgraph 技师
    A[故障提报<br/>文字/语音/拍照] --> B[黑话转写]
  end
  subgraph Agent
    B --> C[增强RAG检索]
    C --> D[SCADA实时校验]
    D --> E[多源证据融合]
    E --> F{置信度≥0.75?}
    F -- 否 --> G[人工专家审核]
    F -- 是 --> H[LOTO安全校验]
    H --> I[结构化诊断JSON]
  end
  subgraph 业务系统
    I --> J[ERP备件核验]
    J --> K[EAM智能派工]
    K --> L[技师完工回填]
    L --> M[专家复核]
    M --> N[脱敏沉淀知识库]
    N -.数据飞轮.-> C
  end
```

### 2.2 As-Is 对照

```mermaid
flowchart LR
  A1[技师翻纸质/PDF手册] --> A2[电话/微信找专家]
  A2 --> A3[专家口述经验]
  A3 --> A4[手工填工单]
  A4 --> A5[人工查备件/找主管签字]
  A5 --> A6[维修后经验留在个人笔记]
```

## 3. LangGraph 诊断 Agent 架构技术规格图（Mermaid）

```mermaid
flowchart TB
  IN[多模态输入层<br/>文本/语音/图像] --> SL[黑话转写层]
  SL --> KB[解析与混合检索层<br/>锚点分块+向量+BM25+图谱]
  KB --> TL[工具调用层<br/>Scada-LTS / ERP / EAM]
  TL --> RS[推理与安全层<br/>LangGraph+置信度+LOTO校验]
  RS --> OUT[结构化JSON工单+数据飞轮]
```

### 3.1 节点与状态

| 节点 | 职责 | 关键状态字段 |
|---|---|---|
| intake | 接收多模态输入、设备/故障码抽取 | session_id / device_id / raw_query |
| rewrite | 黑话转写、注入剥离、标准化 Query | normalized_query / injection_flags |
| retrieve | 增强 RAG：Dense+BM25+RRF+Reranker+图谱 | evidence / graph_paths / retrieval_conf |
| scada | 实时测点与告警（超时 5s→重试≤2→降级） | scada_points / alarms / data_status |
| fuse | 多源证据融合与冲突分析 | facts / candidates / conflicts |
| reason | 根因推理与置信度评估 | diagnosis / confidence_score |
| safety | 《电气安全红线十条》+ LOTO 校验 | safety_ok / violations |
| confidence_branch | ≥0.75 自动输出；<0.75 人工 interrupt | requires_human_review |
| json_out | 强制六要素 JSON Schema 输出 | diagnosis_json |
| workorder | ERP 备件 → EAM 工单 → 派工候选 | workorder / spares / dispatch |

## 4. 数据资产与知识底座

- 教学知识库：17 份业务文档 / 8 个目录；
  《50个故障案例库.md》50 个案例（五段式）。
- 解析链路：多格式文档 → （MinerU，本机未真跑，标降级）→ 锚点分块 → 元数据打标 →
  向量库（Milvus/Qdrant 契约）+ Neo4j 图谱（五元组）。
- Chunk 元数据：source / section / page / device / fault_code /
  memory_type=long_term / entity_id。
- 教学库不含 ERR04/ERR02/KM1/QF2/IGBT/汇川（实测计数 0）；相关演示一律标 MOCK。

## 5. 接口设计

### 5.1 Scada-LTS

- 认证：HTTP Basic / Session Cookie（POST /api/login）。
- 测点：GET /api/point_value/getValue/{xid}、GET /api/point_value/getLatestValues。
- 告警：GET /api/events/search?acknowledged=false&alarmLevel={level}。
- Agent 联动：知识库判定过欠压 → 调测点交叉校验 → 超阈值拉升置信度；活跃告警触发黑话转写与图谱锚定。
- 本机无 Java/Maven，未真实部署；契约与示例响应见《工业数据源盘点清册与Scada-LTS接口契约》。

### 5.2 ERP / EAM

- ERP：part_no + site_id → local_stock / safety_stock / is_shortage / bin_location / cross_warehouse。
- EAM：POST /api/eam/v1/workorder/create_and_dispatch，承接六要素 JSON；<0.75 转人工，≥0.75 走自动派工候选（主管审批后生效）。

## 6. 六要素输出 JSON Schema（严格溯源）

```json
{
  "type": "object",
  "required": [
    "fault_classification",
    "confidence_score",
    "evidence_sources",
    "repair_steps_with_safety",
    "required_spares",
    "estimated_hours_and_level"
  ],
  "properties": {
    "fault_classification": {
      "type": "object",
      "required": [
        "device_id",
        "fault_type",
        "fault_code",
        "root_cause"
      ],
      "properties": {
        "device_id": {
          "type": "string",
          "example": "EQ-PORT-CRANE-03"
        },
        "fault_type": {
          "type": "string"
        },
        "fault_code": {
          "type": "string",
          "example": "ERR04"
        },
        "root_cause": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "candidate": {
                "type": "string"
              },
              "status": {
                "type": "string",
                "enum": [
                  "CANDIDATE",
                  "待现场检测确认",
                  "CONFIRMED"
                ]
              }
            }
          }
        }
      }
    },
    "confidence_score": {
      "type": "number",
      "minimum": 0,
      "maximum": 1
    },
    "evidence_sources": {
      "type": "array",
      "items": {
        "type": "object",
        "required": [
          "source"
        ],
        "properties": {
          "source": {
            "type": "string"
          },
          "section": {
            "type": "string"
          },
          "data_status": {
            "type": "string",
            "enum": [
              "REAL_KB",
              "HISTORICAL_CASE",
              "MOCK"
            ]
          },
          "source_type": {
            "type": "string",
            "enum": [
              "KNOWLEDGE",
              "MEMORY"
            ]
          }
        }
      }
    },
    "repair_steps_with_safety": {
      "type": "array",
      "minItems": 1,
      "items": {
        "type": "object",
        "required": [
          "step_order",
          "is_safety_warning",
          "action"
        ],
        "properties": {
          "step_order": {
            "type": "integer"
          },
          "is_safety_warning": {
            "type": "boolean"
          },
          "action": {
            "type": "string"
          },
          "warning_source": {
            "type": "string"
          }
        }
      }
    },
    "required_spares": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "part_no": {
            "type": "string"
          },
          "part_name": {
            "type": "string"
          },
          "quantity": {
            "type": "integer"
          },
          "bin_location": {
            "type": "string"
          },
          "stock_status": {
            "type": "string"
          }
        }
      }
    },
    "estimated_hours_and_level": {
      "type": "object",
      "required": [
        "estimated_hours",
        "urgency_level",
        "assignee_skill_required"
      ],
      "properties": {
        "estimated_hours": {
          "type": "number"
        },
        "urgency_level": {
          "type": "string",
          "enum": [
            "P0",
            "P1",
            "P2"
          ]
        },
        "assignee_skill_required": {
          "type": "string"
        }
      }
    }
  },
  "safety_rule": "repair_steps_with_safety 第 1 步必须为 LOTO 五步（停电→验电→放电→挂接地线→挂牌上锁），依据《电气安全红线十条》第 3 条；缺失即拦截重生成。"
}
```

## 7. 安全与合规

1. LOTO 五步置顶（《电气安全红线十条》第 3 条）：停电→验电→放电→挂接地线→挂牌上锁。
2. 低置信度 < 0.75 必须转人工；高风险操作需主管审批。
3. 资质硬过滤：不具备高压电工证者不得推荐执行高风险电气作业。
4. 历史案例只能作为 CANDIDATE，不得直接当作当前设备真实故障。
5. SCADA/ERP/EAM 模拟数据必须标注 MOCK；禁止编造实时测点。

## 8. 交付与验收对照

| 验收项 | 交付位置 |
|---|---|
| 三类角色与痛点 | 《母胎业务解构与 ROI 业务账核算报告》 |
| 6 大 ROI 指标账单 | 同上（xlsx“六大ROI业务账”页） |
| 8 目录 17+ 文件建档 | 《工业数据源盘点清册与Scada-LTS接口契约》 |
| SCADA 可执行验证用例与 Schema | 同上（json.scada.endpoints[].example_python/curl） |
| ERP 备件预占与 EAM 派发 Mock | 同上（json.erp_eam） |
| ≥30 组黑话映射 | 《工业黑话与规范术语映射词典V1.0》 |
| 泳道图 + LangGraph 架构 + 六要素 Schema | 本 PRD |
