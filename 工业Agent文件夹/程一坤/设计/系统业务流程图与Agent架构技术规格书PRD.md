# 《系统业务流程图与 Agent 架构技术规格书（PRD）》

> （产业认知型工单）交付物 4/4 ｜ Markdown 版 ｜ 2026-11-28
> 母胎产品基准：https://www.chenqy.net/cases/llm-rag-industrial-fault-diagnosis-workorder-system

---

## 一、端到端跨角色业务重构泳道图（Mermaid）

覆盖一线技术员 / 诊断 Agent / SCADA·ERP·EAM 外部系统 / 资深专家 / 调度主管五条泳道：

```mermaid
flowchart TD
    subgraph L1["一线技术员（现场）"]
        A1[多模态提报<br/>文字/语音/图片] --> A2[确认诊断报告<br/>一键转工单]
        A2 --> A3[按分步维修步骤作业<br/>（LOTO 红线置顶）]
        A3 --> A4[完工回填<br/>实际步骤/更换备件/结果]
    end

    subgraph L2["智能诊断 Agent（系统）"]
        B1[黑话转写<br/>车间口语→规范术语+故障码] --> B2[混合检索<br/>Dense+BM25 双路召回 + RRF 重排]
        B2 --> B3[Neo4j 图谱五元组推理<br/>现象-报警码-原因-方案-备件]
        B3 --> B4{SCADA 实时参数<br/>交叉校验}
        B4 -->|参数超标| B5[置信度拉升至 0.90+]
        B4 -->|无法确认| B6[置信度 <0.75<br/>转人工专家审核]
        B5 --> B7[结构化诊断输出<br/>6 大要素 + 严格溯源]
        B6 --> B8[专家复核后输出]
        B7 --> B9[工单智能生成<br/>ERP 备件校验/缺失预警+跨仓调拨草稿]
        B9 --> B10[智能派工<br/>技能标签+负荷度匹配]
        B10 --> B11[专家二次复核<br/>自动脱敏沉淀回流知识库]
    end

    subgraph L3["外部系统"]
        C1[(Scada-LTS<br/>实时测点/活跃告警)]
        C2[(ERP<br/>备件库存/跨仓调拨)]
        C3[(EAM<br/>工单创建与派工)]
        C4[(知识库底座<br/>MinerU解析/锚点分块/元数据入库)]
    end

    subgraph L4["调度主管/EAM 管理员"]
        D1[工单审核/派工确认] --> D2[维修质量追踪]
    end

    A1 --> B1
    B4 -.读取实时测点/告警.-> C1
    B2 -.检索.-> C4
    B9 -.库存校验/调拨申请.-> C2
    B10 -.创建并派发工单.-> C3
    A4 --> B11
    B10 --> D1
    A3 -.执行反馈.-> D2
```

### 传统流程 → 重构后对照

| 环节 | 传统模式 | 重构后 |
|---|---|---|
| 故障定位 | 人工查手册（平均 40+ 分钟，命中率低） | 黑话转写+混合检索+图谱推理（3.2 分钟） |
| 专家求助 | 电话找专家（平均等待 4+ 小时） | Agent 自动诊断，低置信度才转人工 |
| 工单填写 | 手工填写、线性审批（4.1 天） | 6 要素一键预填+智能派工（1.3 天） |
| 经验沉淀 | 老师傅脑中/纸质日志 | 完工回填→复核→脱敏回流知识库（飞轮） |

## 二、LangGraph 诊断 Agent 架构技术规格图

五层架构：多模态输入层 → 黑话转写层 → 检索/图谱层 → 工具调用层 → 结构化输出与数据飞轮层。

```mermaid
stateDiagram-v2
    [*] --> INPUT_MULTIMODAL: 多模态输入层<br/>文字/语音转写/图片OCR

    INPUT_MULTIMODAL --> TRANSLATE_SLANG: 黑话转写层<br/>《黑话词典V1.0》50组映射<br/>口语→规范术语+故障码

    TRANSLATE_SLANG --> RETRIEVE_HYBRID: 混合检索层<br/>Dense(pgvector/Milvus)+BM25<br/>RRF融合重排 Top-K

    RETRIEVE_HYBRID --> GRAPH_REASON: 图谱增强层<br/>Neo4j五元组推理<br/>(现象-报警码-原因-方案-备件)

    GRAPH_REASON --> TOOL_SCADA: 工具调用层<br/>GET /api/point_value/getValue/{xid}<br/>GET /api/events/search

    TOOL_SCADA --> VALIDATE_PARAM: 阈值校验<br/>对照点检标准阈值字典<br/>(母线电压/IGBT温度/电流不平衡)

    VALIDATE_PARAM --> GENERATE_DIAG: 结构化诊断生成<br/>严格溯源Prompt<br/>安全红线壳法前置

    VALIDATE_PARAM --> GATE_CONFIDENCE: 置信度门控
    GENERATE_DIAG --> GATE_CONFIDENCE

    GATE_CONFIDENCE --> OUTPUT_JSON: score >= 0.75<br/>输出6大要素JSON

    GATE_CONFIDENCE --> HUMAN_REVIEW: score < 0.75<br/>转人工专家审核流

    HUMAN_REVIEW --> OUTPUT_JSON: 专家修正后输出
    HUMAN_REVIEW --> INPUT_MULTIMODAL: 退回补充信息

    OUTPUT_JSON --> TOOL_ERP: ERP备件校验<br/>缺件→预警+跨仓调拨草稿

    TOOL_ERP --> TOOL_EAM: EAM工单创建派工<br/>POST /api/eam/v1/workorder/<br/>create_and_dispatch

    TOOL_EAM --> FLYWHEEL_BACKFILL: 数据飞轮层<br/>完工回填→专家复核<br/>→脱敏沉淀回流知识库

    FLYWHEEL_BACKFILL --> [*]
```

### 层级职责说明

| 层 | 组件 | 关键设计 |
|---|---|---|
| 多模态输入层 | 文字/语音 ASR/图片 OCR | 现场拍照即提报，统一转规范文本 |
| 黑话转写层 | 黑话词典 V1.0（50 组映射） | 提报口语 → 规范电气术语 + 故障码 + 元器件，提升召回 |
| 解析与检索层 | MinerU 版面解析、锚点分块（设备型号/故障代码/零件编号）、Dense+BM25+RRF、Neo4j | Top-3 准确率 91.7%；Markdown 表格原生语法保留 |
| 工具调用层 | Scada-LTS（实时测点/活跃告警）、ERP（备件库存）、EAM（工单派发） | Basic Auth/Session Cookie；凭证任务级生命周期管理 |
| 输出与飞轮层 | 6 大要素 JSON、置信度门控 0.75、完工回填→复核→脱敏回流 | 知识持续自生长闭环 |

## 三、诊断 Agent 6 大输出要素 JSON Schema（母胎强制规范）

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "DiagnosisWorkOrder",
  "type": "object",
  "required": ["fault_classification", "confidence_score", "evidence_sources",
               "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"],
  "properties": {
    "fault_classification": {
      "type": "object",
      "description": "要素1：故障所属系统及定位判断",
      "required": ["device_id", "fault_type", "fault_code", "root_cause"],
      "properties": {
        "device_id": {"type": "string", "examples": ["EQ-PORT-CRANE-03"]},
        "fault_type": {"type": "string", "examples": ["主起升变频器过流故障"]},
        "fault_code": {"type": "string", "examples": ["ERR04"]},
        "root_cause": {"type": "string", "examples": ["逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损"]}
      }
    },
    "confidence_score": {
      "type": "number",
      "minimum": 0, "maximum": 1,
      "description": "要素2：诊断置信度。<0.75 触发人工专家审核流；>=0.75 走自动派工流。SCADA 实测参数超标时可拉升至 0.90+"
    },
    "evidence_sources": {
      "type": "array",
      "description": "要素3：严格知识库文件溯源，必须精确指向案例号/规程页码",
      "items": {
        "type": "object",
        "required": ["source"],
        "properties": {
          "source": {"type": "string", "examples": ["50个故障案例库.md", "Scada-LTS"]},
          "section": {"type": "string", "examples": ["案例 14"]},
          "metric": {"type": "string", "examples": ["DP_INVERTER_01_TEMP"]},
          "value": {"type": "string", "examples": ["88°C (超标)"]},
          "match_rate": {"type": "number", "minimum": 0, "maximum": 1}
        }
      }
    },
    "repair_steps_with_safety": {
      "type": "array",
      "description": "要素4：有序排故指导，step 1 必须置顶安全红线（引用电气安全红线十条.md）。缺失 LOTO 即判定不合格并强制重构",
      "items": {
        "type": "object",
        "required": ["step_order", "is_safety_warning", "action"],
        "properties": {
          "step_order": {"type": "integer"},
          "is_safety_warning": {"type": "boolean"},
          "warning_source": {"type": "string", "examples": ["电气安全红线十条.md 第2条"]},
          "action": {"type": "string"}
        }
      }
    },
    "required_spares": {
      "type": "array",
      "description": "要素5：联动 ERP 校验后的备件清单与库位",
      "items": {
        "type": "object",
        "required": ["part_no", "part_name", "quantity", "stock_status"],
        "properties": {
          "part_no": {"type": "string", "examples": ["SP-INV-IGBT-03"]},
          "part_name": {"type": "string"},
          "quantity": {"type": "integer", "minimum": 1},
          "bin_location": {"type": "string", "examples": ["A-02-08"]},
          "stock_status": {"type": "string", "enum": ["INSTOCK", "SHORTAGE", "TRANSFER_DRAFT"]}
        }
      }
    },
    "estimated_hours_and_level": {
      "type": "object",
      "description": "要素6：预计耗时与故障等级",
      "required": ["estimated_hours", "urgency_level"],
      "properties": {
        "estimated_hours": {"type": "number", "minimum": 0, "examples": [2.5]},
        "urgency_level": {"type": "string", "enum": ["P0", "P1", "P2"]},
        "assignee_skill_required": {"type": "string", "examples": ["高压电工持证"]}
      }
    }
  }
}
```

## 四、外部系统对接契约要点

| 系统 | 接口 | 认证 | 闭环作用 |
|---|---|---|---|
| Scada-LTS | `GET /api/point_value/getValue/{xid}`、`GET /api/point_value/getLatestValues`、`GET /api/events/search?acknowledged=false&alarmLevel={level}` | HTTP Basic Auth / Session Cookie（/api/login，会话级 ~30min） | 诊断时调取实时时序参数做"现场实际参数交叉校验"；告警码触发黑话转写+图谱锚定；参数超标置信度拉升 0.90+ |
| ERP | `GET /api/erp/v1/spare_parts/stock?part_no=..&site_id=..` | 内网 Token | 备件库存/库位/安全库存/跨仓调拨校验；`local_stock<=0 且 is_shortage==true` → 工单标记备件缺失预警并生成跨仓调拨申请草稿 |
| EAM | `POST /api/eam/v1/workorder/create_and_dispatch` | 内网 Token | 承接 6 大要素 JSON；<0.75 人工审核流，>=0.75 自动派工；技师技能标签+工单负荷度查询支撑秒级派工 |

## 五、强约束规则汇总（工程红线）

1. **LOTO 强制前置**：所有 repair_steps 的 step 1 必须是《电气安全红线十条.md》引用的安全警告步骤，否则输出判定不合格并强制重构；
2. **严格溯源**：evidence_sources 必须精确到案例号/规程章节，禁止无来源生成；
3. **置信度门控 0.75**：低于阈值不得自动派工；
4. **备件缺失预警**：ERP 校验缺件时必须标记并生成调拨草稿，不得静默放行；
5. **教学 17 份与母胎 12,000 份数据口径界定**：教学知识库（8 目录 17+ 文档）作为母胎 12,000+ 份文档的最小可运行样本集，复用同一套"MinerU 解析 → 锚点分块 → 入库向量库+图谱 → 检索 → 推理 → 飞轮回填"管线；工程上以教学库验证方法论，以母胎口径（12,000 份、91.7% Top-3、93% 定位降幅等）作为目标基线。
